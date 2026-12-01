"""The candidate portal: where someone who applied sees how each of their applications
is going, answers what's pending, and can withdraw. No account: a signed link is the
key, for one person at one company, and it expires.

What the portal says is the candidate's side of the process. Internal stages become
four public steps, and nothing the team writes about them (notes, scores, evidence,
who reviewed) ever leaves through here.
"""

import hashlib
from dataclasses import dataclass
from datetime import timedelta
from types import SimpleNamespace

from django.conf import settings
from django.core import signing
from django.core.cache import cache
from django.db import transaction
from django.utils import timezone

from accounts.models import normalize_email
from candidates import pipeline
from candidates.models import Application, Candidate
from events.models import EventType, OutboxEvent
from jobs.models import StageKind

SALT = "candidates.portal"
VALID_FOR = timedelta(days=30)
# Asking for the link again within this time sends nothing new.
RESEND_SECONDS = 10 * 60

RECEIVED, IN_REVIEW, INTERVIEW, FINISHED = "received", "in_review", "interview", "finished"
STEPS = (RECEIVED, IN_REVIEW, INTERVIEW, FINISHED)
STEP_OF = {
    StageKind.APPLIED: RECEIVED,
    StageKind.SCREENING: IN_REVIEW,
    StageKind.INTERVIEW: INTERVIEW,
    # An offer is for the team to make in person: until then, still interviewing.
    StageKind.OFFER: INTERVIEW,
    StageKind.HIRED: FINISHED,
    StageKind.REJECTED: FINISHED,
}
HIRED, NOT_SELECTED, WITHDRAWN = "hired", "not_selected", "withdrawn"
ENDED = (StageKind.HIRED, StageKind.REJECTED)


class ExpiredError(Exception):
    """A real link, past its time."""


class FinishedError(Exception):
    """The application already ended: nothing to withdraw."""


def _digest(email: str) -> str:
    # The link dies with the address it was sent to, if that ever changes.
    return hashlib.sha256(email.encode()).hexdigest()[:16]


def token(candidate: Candidate) -> str:
    return signing.dumps(
        {"c": str(candidate.company_id), "k": candidate.id, "e": _digest(candidate.email)},
        salt=SALT,
    )


def url(candidate: Candidate) -> str:
    return f"{settings.PUBLIC_APP_URL.rstrip('/')}/portal/{token(candidate)}"


def read(value: str) -> tuple[str, int, str]:
    """(company id, candidate id, email digest) of a link Terna signed.

    Raises `signing.BadSignature` for anything else, and `ExpiredError` for one
    that was real but is too old.
    """
    try:
        data = signing.loads(value, salt=SALT, max_age=VALID_FOR)
    except signing.SignatureExpired as exc:
        raise ExpiredError from exc
    try:
        return str(data["c"]), int(data["k"]), str(data["e"])
    except (KeyError, TypeError, ValueError) as exc:
        raise signing.BadSignature from exc


def read_expired(value: str) -> tuple[str, int, str] | None:
    """The same, ignoring its age: to send a fresh link to whom this one was for."""
    try:
        data = signing.loads(value, salt=SALT)
        return str(data["c"]), int(data["k"]), str(data["e"])
    except (signing.BadSignature, KeyError, TypeError, ValueError):
        return None


def candidate_for(candidate_id: int, digest: str) -> Candidate | None:
    """The link's person, in the active company, if the link still names them."""
    candidate = Candidate.objects.filter(pk=candidate_id).first()
    if candidate is None or _digest(candidate.email) != digest:
        return None
    return candidate


@dataclass(frozen=True)
class Closing:
    subject: str
    body: str
    sent_at: object


@dataclass(frozen=True)
class Standing:
    """Where an application stands, as the candidate is told."""

    step: str
    since: object
    outcome: str | None = None
    closing: Closing | None = None


def _step_before(application: Application) -> str:
    """The step before the last move, from the event that recorded it."""
    moved = (
        OutboxEvent.objects.filter(
            type=EventType.APPLICATION_STAGE_CHANGED, entity_id=str(application.id)
        )
        .order_by("-id")
        .values_list("payload", flat=True)
        .first()
    )
    kind = (moved or {}).get("from", {}).get("kind")
    step = STEP_OF.get(kind, IN_REVIEW)
    return IN_REVIEW if step == FINISHED else step


def standing(application: Application) -> Standing:
    from messaging import templates
    from messaging.models import EmailMessage, TemplateKind

    kind = application.stage.kind
    step = STEP_OF.get(kind, IN_REVIEW)
    since = application.stage_entered_at
    if kind == StageKind.HIRED:
        return Standing(FINISHED, since, HIRED)
    if kind != StageKind.REJECTED:
        return Standing(step, since)
    if application.rejection_reason == Application.RejectionReason.WITHDREW:
        return Standing(FINISHED, since, WITHDRAWN)

    message = (
        EmailMessage.objects.filter(application=application, kind=TemplateKind.REJECTION)
        .order_by("-id")
        .first()
    )
    if message is not None and message.status == EmailMessage.Status.QUEUED:
        # The team chose when to tell them (often the next morning): the portal
        # doesn't break the news before the message does.
        return Standing(_step_before(application), None)
    if message is not None and message.status == EmailMessage.Status.SENT:
        # As it reached them: a link to the portal in it is the one they're using.
        late = {"portal.url": url(application.candidate)}
        closing = Closing(
            templates.render(message.subject, late),
            templates.render(message.body, late),
            message.sent_at,
        )
        return Standing(FINISHED, message.sent_at, NOT_SELECTED, closing)
    return Standing(FINISHED, since, NOT_SELECTED)


def answers_link(application: Application) -> dict | None:
    """The questions still waiting for an answer, if any: a link and its deadline."""
    from answers.models import AnswerRequest
    from answers.services import portal_token

    request = getattr(application, "answer_request", None)
    if (
        request is None
        or request.status == AnswerRequest.Status.SUBMITTED
        or request.expired
        or application.stage.kind in ENDED
    ):
        return None
    return {
        "token": portal_token(request),
        "status": request.status,
        "expires_at": request.expires_at,
    }


def withdraw(application: Application) -> Application:
    """The candidate steps out: their application ends as withdrawn, the board hears it
    at once, and any email still waiting to go to them about it is called off."""
    from messaging.models import EmailMessage

    if application.stage.kind in ENDED:
        raise FinishedError
    rejected = application.job.stages.get(kind=StageKind.REJECTED)
    with transaction.atomic():
        moved = pipeline.move(
            application.id,
            rejected,
            expected_stage_id=application.stage_id,
            reason=Application.RejectionReason.WITHDREW,
            event=EventType.APPLICATION_WITHDRAWN,
            # Candidates have no account: the event names them, without a user id.
            actor=SimpleNamespace(id=None, full_name=application.candidate.full_name),
        )
        EmailMessage.objects.filter(
            application=application,
            status=EmailMessage.Status.QUEUED,
            scheduled_for__gt=timezone.now(),
        ).update(status=EmailMessage.Status.CANCELED)
    return moved


def send_link(email: str) -> bool:
    """Email the portal link to whoever applied with this address, in the active
    company. Nothing happens for an unknown address, or again within minutes; the
    caller answers the same either way."""
    from messaging import sending
    from messaging.models import TemplateKind

    candidate = Candidate.objects.filter(email=normalize_email(email)).first()
    if candidate is None:
        return False
    if not cache.add(f"portal-link:{candidate.company_id}:{candidate.id}", True, RESEND_SECONDS):
        return False
    application = (
        candidate.applications.select_related("job", "stage").order_by("-created_at").first()
    )
    if application is None:
        return False
    with transaction.atomic():
        sending.queue_from_template(application, TemplateKind.PORTAL_LINK)
    return True
