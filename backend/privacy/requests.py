"""Data requests: someone asks, from their portal, to see, correct, erase or stop
the use of their data, confirms it from their email, and the company answers
within the law's deadline, on the record.

Deadlines from receipt (the confirmation): 20 business days under the LFPDPPP
(Art. 32; weekends don't count, public holidays aren't tracked), one month under
the GDPR (Art. 12(3)). The earlier one is the one shown and alerted on, five days
ahead.
"""

from datetime import date, datetime, timedelta

from dateutil.relativedelta import relativedelta
from django.core import signing
from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from accounts.models import Membership
from candidates.models import Application, Candidate
from events.models import EventType
from events.outbox import emit
from privacy import retention
from privacy.models import DataRequest, PurgedApplication

CONFIRM_SALT = "privacy.request.confirm"
CONFIRM_FOR = 48 * 3600
EXPORT_SALT = "privacy.request.export"
EXPORT_DAYS = 7
LFPDPPP_BUSINESS_DAYS = 20
ALERT_DAYS = 5


class RequestError(ValueError):
    """Something a request can't do now; `code` says why."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def business_days_after(start: date, days: int) -> date:
    current = start
    left = days
    while left:
        current += timedelta(days=1)
        if current.weekday() < 5:
            left -= 1
    return current


def deadlines(received: datetime) -> tuple[date, date]:
    """(LFPDPPP, GDPR) deadlines for a request received at `received`."""
    day = timezone.localdate(received)
    return business_days_after(day, LFPDPPP_BUSINESS_DAYS), day + relativedelta(months=1)


def _reference() -> str:
    latest = DataRequest.objects.aggregate(n=Max("id"))["n"] or 0
    count = DataRequest.objects.count() + 1
    return f"SOL-{max(count, latest + 1):04d}"


def confirm_token(request: DataRequest) -> str:
    return signing.dumps({"c": str(request.company_id), "r": request.pk}, salt=CONFIRM_SALT)


def export_token(request: DataRequest) -> str:
    return signing.dumps({"c": str(request.company_id), "r": request.pk}, salt=EXPORT_SALT)


def read(value: str, salt: str, max_age: int) -> tuple[str, int] | None:
    """(company id, request id) of a link Terna signed, while it lasts."""
    try:
        data = signing.loads(value, salt=salt, max_age=max_age)
        return str(data["c"]), int(data["r"])
    except (signing.BadSignature, KeyError, TypeError, ValueError):
        return None


def _admins() -> list[str]:
    return [
        str(pk)
        for pk in Membership.objects.filter(role=Membership.Role.ADMIN).values_list(
            "user_id", flat=True
        )
    ]


def _anchor(candidate: Candidate | None) -> int | None:
    """The application a notification about this person points at."""
    if candidate is None:
        return None
    return (
        Application.objects.filter(candidate=candidate)
        .order_by("-created_at")
        .values_list("pk", flat=True)
        .first()
    )


def _emit(kind: EventType, request: DataRequest, actor=None, **extra) -> None:
    payload = {
        "reference": request.reference,
        "kind": request.kind,
        "due_on": request.due_on,
        **extra,
    }
    anchor = _anchor(request.candidate)
    if anchor:
        payload["application_id"] = anchor
    emit(
        kind,
        entity_type="data_request",
        entity_id=request.pk,
        label=request.reference,
        payload=payload,
        **({"actor": actor} if actor is not None else {}),
    )


def create(candidate: Candidate, kind: str, details: str, language: str) -> DataRequest:
    """A request from the portal, unconfirmed until they open the email we send."""
    from privacy.tasks import send_request_email

    with transaction.atomic():
        request = DataRequest.objects.create(
            reference=_reference(),
            kind=kind,
            candidate=candidate,
            details=details,
            language=language if language in ("es", "en") else "es",
        )
        company_id = str(request.company_id)
        transaction.on_commit(
            lambda: send_request_email.delay(company_id, request.pk, "confirm", candidate.email)
        )
    return request


def confirm(request: DataRequest, now: datetime | None = None) -> DataRequest:
    if request.status != DataRequest.Status.UNCONFIRMED:
        return request  # opening the link twice changes nothing
    now = now or timezone.now()
    lfpdppp, gdpr = deadlines(now)
    with transaction.atomic():
        request.status = DataRequest.Status.RECEIVED
        request.received_at = now
        request.lfpdppp_due, request.gdpr_due = lfpdppp, gdpr
        request.due_on = min(lfpdppp, gdpr)
        request.save()
        _emit(EventType.DATA_REQUEST_RECEIVED, request, actor=None, notify=_admins())
    return request


def _require_open(request: DataRequest) -> None:
    if not request.open:
        raise RequestError("request_closed")


def start(request: DataRequest, user) -> DataRequest:
    _require_open(request)
    request.status = DataRequest.Status.IN_PROGRESS
    request.save(update_fields=["status"])
    return request


def _finish(request: DataRequest, user, resolution: str) -> DataRequest:
    request.status = DataRequest.Status.RESOLVED
    request.resolved_at = timezone.now()
    request.resolved_by_name = getattr(user, "full_name", "")
    request.resolution = resolution
    request.save()
    _emit(EventType.DATA_REQUEST_RESOLVED, request, actor=user)
    return request


def resolve(request: DataRequest, user, *, note: str = "", changes: dict | None = None):
    """Do what was asked:
    - access: an export is prepared by a worker; the request is resolved, and the
      person gets the link, when it's ready;
    - rectification: the corrections are applied to their record;
    - cancellation: every application of theirs is purged, and so are they;
    - opposition: the company says what it stopped doing.
    """
    from privacy.tasks import build_export, erase_person, send_request_email

    _require_open(request)
    candidate = request.candidate
    if candidate is None:
        raise RequestError("request_no_person")

    if request.kind == DataRequest.Kind.ACCESS:
        with transaction.atomic():
            request.status = DataRequest.Status.IN_PROGRESS
            request.resolution = note
            request.resolved_by_name = user.full_name
            request.save(update_fields=["status", "resolution", "resolved_by_name"])
            company_id = str(request.company_id)
            transaction.on_commit(lambda: build_export.delay(company_id, request.pk))
        return request

    if request.kind == DataRequest.Kind.RECTIFICATION:
        fields = {k: v for k, v in (changes or {}).items() if v not in (None, "")}
        if not fields and not note:
            raise RequestError("rectification_empty")
        with transaction.atomic():
            for field, value in fields.items():
                setattr(candidate, field, value)
            if fields:
                candidate.save(update_fields=[*fields, "updated_at"])
            summary = ", ".join(sorted(fields)) or "—"
            _finish(request, user, note or summary)
            email = candidate.email
            company_id = str(request.company_id)
            transaction.on_commit(
                lambda: send_request_email.delay(company_id, request.pk, "resolved", email)
            )
        return request

    if request.kind == DataRequest.Kind.CANCELLATION:
        if Application.objects.filter(candidate=candidate).exclude(hold_reason="").exists():
            # Kept for a legal reason: the request is answered with that reason.
            raise RequestError("request_on_hold")
        # Deleting files and rows is a worker's job, not the request's.
        with transaction.atomic():
            request.status = DataRequest.Status.IN_PROGRESS
            request.resolution = note
            request.resolved_by_name = user.full_name
            request.save(update_fields=["status", "resolution", "resolved_by_name"])
            company_id = str(request.company_id)
            transaction.on_commit(lambda: erase_person.delay(company_id, request.pk))
        return request

    with transaction.atomic():
        _finish(request, user, note)
        email = candidate.email
        company_id = str(request.company_id)
        transaction.on_commit(
            lambda: send_request_email.delay(company_id, request.pk, "resolved", email)
        )
    return request


def erase(request: DataRequest) -> DataRequest:
    """Purge every application of the person, then the person: the request keeps
    only that it was asked and answered. Interrupted, it's run again from where the
    rows say it stopped."""
    from privacy.tasks import send_request_email

    candidate = request.candidate
    if candidate is None:
        return request
    email = candidate.email
    for application in Application.objects.filter(candidate=candidate):
        retention.purge_application(application, reason=PurgedApplication.Reason.REQUEST)
    with transaction.atomic():
        Candidate.objects.filter(pk=candidate.pk).delete()
        request.refresh_from_db()
        request.details = ""
        _finish(request, SimpleUser(request.resolved_by_name), request.resolution)
        company_id = str(request.company_id)
        transaction.on_commit(
            lambda: send_request_email.delay(company_id, request.pk, "resolved", email)
        )
    return request


def export_done(request: DataRequest, key: str) -> DataRequest:
    """The worker made the export: the access request is resolved with its link."""
    from privacy.tasks import send_request_email

    with transaction.atomic():
        request.export_key = key
        request.export_expires_at = timezone.now() + timedelta(days=EXPORT_DAYS)
        request.save(update_fields=["export_key", "export_expires_at"])
        _finish(request, SimpleUser(request.resolved_by_name), request.resolution)
        email = request.candidate.email if request.candidate else ""
        company_id = str(request.company_id)
        if email:
            transaction.on_commit(
                lambda: send_request_email.delay(company_id, request.pk, "export", email)
            )
    return request


class SimpleUser:
    """Someone named, acting through a worker after they asked."""

    def __init__(self, name: str) -> None:
        self.id = None
        self.full_name = name


def reject(request: DataRequest, user, reason: str) -> DataRequest:
    from privacy.tasks import send_request_email

    _require_open(request)
    with transaction.atomic():
        request.status = DataRequest.Status.REJECTED
        request.resolved_at = timezone.now()
        request.resolved_by_name = user.full_name
        request.resolution = reason
        request.save()
        _emit(EventType.DATA_REQUEST_REJECTED, request, actor=user)
        email = request.candidate.email if request.candidate else ""
        company_id = str(request.company_id)
        if email:
            transaction.on_commit(
                lambda: send_request_email.delay(company_id, request.pk, "rejected", email)
            )
    return request


def alert_due(now: datetime | None = None) -> int:
    """Admins hear about each open request five days before its deadline, once."""
    now = now or timezone.now()
    soon = timezone.localdate(now) + timedelta(days=ALERT_DAYS)
    due = DataRequest.objects.filter(
        status__in=(DataRequest.Status.RECEIVED, DataRequest.Status.IN_PROGRESS),
        due_on__lte=soon,
        warned_at__isnull=True,
    ).select_related("candidate")
    count = 0
    admins = _admins()
    for request in due:
        with transaction.atomic():
            claimed = DataRequest.objects.filter(pk=request.pk, warned_at__isnull=True).update(
                warned_at=now
            )
            if not claimed:
                continue
            _emit(EventType.DATA_REQUEST_DUE, request, actor=None, notify=admins)
            count += 1
    return count


def expire_exports(now: datetime | None = None) -> int:
    """Delete exports whose links expired: they hold everything about someone."""
    now = now or timezone.now()
    expired = list(DataRequest.objects.exclude(export_key="").filter(export_expires_at__lte=now))
    for request in expired:
        retention._delete_objects([request.export_key], [])
        DataRequest.objects.filter(pk=request.pk).update(export_key="")
    return len(expired)
