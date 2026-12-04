"""Purging candidates' personal data once the company no longer needs it.

An application is due when it has been closed (rejected, withdrawn or not
chosen) for the company's `closed_months`, or hired for `hired_months` (0 keeps
hired people). Admins are told `notice_days` ahead; nothing is purged that they
weren't told about that long before, and an application on legal hold never is.

Purging one application, in an order that a crash can't turn into orphans:
1. Delete its objects in storage: the résumé, every recording and everything made
   from them (HLS, thumbnails, audio). Deleting something already gone is fine.
2. In one transaction: redact its events, take it out of any terna's reasons,
   delete its rows (cascading to answers, transcripts, embeddings, clips,
   interviews, scorecards, emails, comments, notifications, consent records), its
   résumé and, if nothing else of theirs is left, the candidate; then mark its
   analytics record purged and write the anonymous ledger entry.
If step 2 fails, the rows still name every key, so the next run deletes them
again (as no-ops) and finishes. If step 1 is interrupted, the same.
"""

import logging
from datetime import datetime, timedelta

from dateutil.relativedelta import relativedelta
from django.conf import settings
from django.db import transaction
from django.db.models import Q, QuerySet
from django.utils import timezone

from accounts.models import Membership
from analytics.models import ApplicationFact
from answers import media
from answers.models import Answer
from candidates import blind
from candidates.models import Application, Candidate, ConsentRecord, Resume
from core.storage import s3_client
from events.models import EventType
from events.outbox import emit
from jobs.models import StageKind
from privacy import redaction
from privacy.models import PurgedApplication, RetentionPolicy
from shortlists.models import Finalist, Shortlist

logger = logging.getLogger(__name__)


def policy() -> RetentionPolicy:
    found, _ = RetentionPolicy.objects.get_or_create()
    return found


def _closed_before(months: int, at: datetime) -> datetime:
    return at - relativedelta(months=months)


def due(at: datetime, rules: RetentionPolicy | None = None) -> QuerySet[Application]:
    """Applications the policy says should be purged by `at`, holds aside."""
    rules = rules or policy()
    when = Q(
        stage__kind=StageKind.REJECTED,
        stage_entered_at__lte=_closed_before(rules.closed_months, at),
    )
    if rules.hired_months:
        when |= Q(
            stage__kind=StageKind.HIRED,
            stage_entered_at__lte=_closed_before(rules.hired_months, at),
        )
    return (
        Application.objects.filter(when)
        .filter(hold_reason="")
        .select_related("stage", "job", "candidate")
        .order_by("stage_entered_at", "id")
    )


def announce(now: datetime | None = None) -> int:
    """Tell the admins about applications to be purged within the notice, once."""
    now = now or timezone.now()
    rules = policy()
    upcoming = list(
        due(now + timedelta(days=rules.notice_days), rules).filter(purge_warned_at__isnull=True)
    )
    if not upcoming:
        return 0
    admins = [
        str(pk)
        for pk in Membership.objects.filter(role=Membership.Role.ADMIN).values_list(
            "user_id", flat=True
        )
    ]
    with transaction.atomic():
        Application.objects.filter(pk__in=[a.pk for a in upcoming]).update(purge_warned_at=now)
        emit(
            EventType.PRIVACY_PURGE_SCHEDULED,
            entity_type="application",
            entity_id=upcoming[0].pk,
            payload={
                "count": len(upcoming),
                "on": (now + timedelta(days=rules.notice_days)).date().isoformat(),
                "notify": admins,
                "application_id": upcoming[0].pk,
            },
            actor=None,
        )
    return len(upcoming)


def ready(now: datetime | None = None) -> QuerySet[Application]:
    """Due now, and announced at least the notice ahead."""
    now = now or timezone.now()
    rules = policy()
    return due(now, rules).filter(
        purge_warned_at__isnull=False,
        purge_warned_at__lte=now - timedelta(days=rules.notice_days),
    )


def storage_keys(application: Application) -> tuple[list[str], list[str]]:
    """The objects that hold this application's data: (keys, prefixes)."""
    keys = []
    if application.resume_id:
        keys += list(
            Resume.objects.filter(pk=application.resume_id).values_list("storage_key", flat=True)
        )
    recordings = [
        key
        for key in Answer.objects.filter(request__application=application).values_list(
            "storage_key", flat=True
        )
        if key
    ]
    return keys + recordings, [media.derived_prefix(key) for key in recordings]


def _delete_objects(keys: list[str], prefixes: list[str]) -> None:
    client = s3_client()
    bucket = settings.STORAGE_BUCKET
    for key in keys:
        client.delete_object(Bucket=bucket, Key=key)
    paginator = client.get_paginator("list_objects_v2")
    for prefix in prefixes:
        for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
            found = [{"Key": item["Key"]} for item in page.get("Contents", [])]
            if found:
                client.delete_objects(Bucket=bucket, Delete={"Objects": found})


def _scrub_ternas(application: Application) -> None:
    """A terna's decision stays, without this person's name in its reason."""
    ids = set(
        Finalist.objects.filter(application=application).values_list("shortlist_id", flat=True)
    )
    ids |= set(Shortlist.objects.filter(chosen=application).values_list("pk", flat=True))
    for shortlist in Shortlist.objects.filter(pk__in=ids):
        cleaned = blind.scrub(shortlist.reason, application)
        if cleaned != shortlist.reason:
            Shortlist.objects.filter(pk=shortlist.pk).update(reason=cleaned)


def purge_application(
    application: Application, now: datetime | None = None, *, reason: str | None = None
) -> None:
    now = now or timezone.now()
    keys, prefixes = storage_keys(application)
    _delete_objects(keys, prefixes)

    with transaction.atomic():
        application = (
            Application.objects.select_for_update(of=("self",))
            .select_related("stage", "candidate")
            .get(pk=application.pk)
        )
        # Deleting the row clears its pk; the anonymous records keep the number.
        pk = application.pk
        candidate = application.candidate
        resume_id = application.resume_id
        reason = reason or (
            PurgedApplication.Reason.HIRED
            if application.stage.kind == StageKind.HIRED
            else PurgedApplication.Reason.CLOSED
        )
        redaction.redact_events(application.pk)
        _scrub_ternas(application)
        ConsentRecord.objects.filter(application=application).delete()
        application.delete()
        if resume_id and not Application.objects.filter(resume_id=resume_id).exists():
            Resume.objects.filter(pk=resume_id).delete()
        if not Application.objects.filter(candidate=candidate).exists():
            # Nothing of theirs is left: the person goes too, with every consent.
            Candidate.objects.filter(pk=candidate.pk).delete()
        ApplicationFact.objects.filter(pk=pk).update(purged_at=now)
        PurgedApplication.objects.get_or_create(
            application_id=pk,
            defaults={
                "job_id": application.job_id,
                "reason": reason,
                "closed_at": application.stage_entered_at,
                "purged_at": now,
            },
        )


def purge(now: datetime | None = None) -> int:
    """Purge everything due and announced. A failure leaves that application for
    the next run; the others go ahead."""
    now = now or timezone.now()
    done = {"closed": 0, "hired": 0}
    for application in list(ready(now)):
        kind = "hired" if application.stage.kind == StageKind.HIRED else "closed"
        try:
            purge_application(application, now)
        except Exception:
            logger.exception("Purging application %s failed; it will be retried", application.pk)
            continue
        done[kind] += 1
    total = done["closed"] + done["hired"]
    if total:
        rules = policy()
        with transaction.atomic():
            emit(
                EventType.PRIVACY_PURGED,
                entity_type="company",
                entity_id=str(rules.company_id),
                payload={
                    "count": total,
                    "closed": done["closed"],
                    "hired": done["hired"],
                    "closed_months": rules.closed_months,
                    "hired_months": rules.hired_months,
                },
                actor=None,
            )
    return total


def hold(application: Application, reason: str, user) -> Application:
    with transaction.atomic():
        application.hold_reason = reason
        application.held_at = timezone.now()
        application.held_by_name = user.full_name
        application.save(update_fields=["hold_reason", "held_at", "held_by_name", "updated_at"])
        emit(
            EventType.APPLICATION_HELD,
            entity_type="application",
            entity_id=application.id,
            label=application.candidate.full_name,
            payload={"job_id": str(application.job_id), "reason": reason},
        )
    return application


def release(application: Application) -> Application:
    with transaction.atomic():
        application.hold_reason = ""
        application.held_at = None
        application.held_by_name = ""
        # Released: due again, so it's announced again before any purge.
        application.purge_warned_at = None
        application.save(
            update_fields=[
                "hold_reason",
                "held_at",
                "held_by_name",
                "purge_warned_at",
                "updated_at",
            ]
        )
        emit(
            EventType.APPLICATION_HOLD_RELEASED,
            entity_type="application",
            entity_id=application.id,
            label=application.candidate.full_name,
            payload={"job_id": str(application.job_id)},
        )
    return application
