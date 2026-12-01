"""Inviting a candidate to answer the job's questions, and their answers.

The candidate has no account: a private link is the key. It opens only their
own application's questions, and stops working when it expires. Formats are
checked here, not only in the browser.
"""

import hashlib
import secrets
from datetime import timedelta
from types import SimpleNamespace

from django.core import signing
from django.db import connection, transaction
from django.db.models import Q
from django.utils import timezone

from answers.models import Answer, AnswerRequest, Transcript, TranscriptSegment
from candidates.models import Application
from events.models import EventType, OutboxEvent
from events.outbox import current_actor, emit
from jobs.models import AnswerFormat, Question

LOOKUP_FUNCTION = "app_answer_request_by_token"
VALID_FOR = timedelta(days=7)
PORTAL_SALT = "answers.portal"


class NoQuestionsError(Exception):
    """The job has no questions to answer."""


class AlreadySubmittedError(Exception):
    """The candidate already sent their answers."""


class ClosedError(Exception):
    """The link expired, or the answers were already sent."""


class FormatNotAllowedError(Exception):
    """The question doesn't take answers in that format."""


class TooLongError(Exception):
    """The text answer is longer than the question allows."""


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def answers_url(token: str) -> str:
    from django.conf import settings

    return f"{settings.PUBLIC_APP_URL.rstrip('/')}/answers/{token}"


def invite(application: Application, *, by=None) -> tuple[AnswerRequest, str]:
    """Send the candidate a link to answer. Inviting again sends a new link, valid for
    another week, and keeps what they already answered; takes spent on a question
    they haven't answered come back."""
    from messaging import sending
    from messaging.models import TemplateKind

    if not Question.objects.filter(job_id=application.job_id).exists():
        raise NoQuestionsError
    token = secrets.token_urlsafe(32)
    actor = current_actor() if by is None else by
    with transaction.atomic():
        request = AnswerRequest.objects.select_for_update().filter(application=application).first()
        if request is not None and request.status == AnswerRequest.Status.SUBMITTED:
            raise AlreadySubmittedError
        if request is None:
            request = AnswerRequest(application=application)
        else:
            answered = {str(pk) for pk in request.answers.values_list("question_id", flat=True)}
            request.takes = {pk: n for pk, n in request.takes.items() if pk in answered}
        request.token_hash = hash_token(token)
        request.invited_at = timezone.now()
        request.expires_at = request.invited_at + VALID_FOR
        request.invited_by_name = getattr(actor, "full_name", "")
        request.save()
        sending.queue_from_template(
            application,
            TemplateKind.ANSWERS_INVITATION,
            extra={
                "answers.url": answers_url(token),
                "answers.deadline": request.expires_at.date().isoformat(),
            },
            actor=actor,
        )
        emit(
            EventType.ANSWERS_INVITED,
            entity_type="application",
            entity_id=application.id,
            label=application.candidate.full_name,
            payload={"job_id": str(application.job_id), "expires_at": request.expires_at},
            actor=actor,
        )
    return request, token


def on_event(event: OutboxEvent) -> None:
    """Outbox consumer: entering a stage that invites to answer sends the link."""
    if event.type != EventType.APPLICATION_STAGE_CHANGED:
        return
    application = (
        Application.objects.select_related("stage", "candidate", "job")
        .filter(id=event.entity_id)
        .first()
    )
    if application is None or not application.stage.invites_to_answer:
        return
    if AnswerRequest.objects.filter(application=application).exists():
        return  # invited before: inviting again is a person's call
    try:
        invite(application, by=SimpleNamespace(id=None, full_name=""))
    except NoQuestionsError:
        return


def portal_token(request: AnswerRequest) -> str:
    """The link to answer as the candidate portal gives it: signed, not stored, and the
    same on every visit (an upload in progress is kept by its link). It works while
    the request does, like the one in the email."""
    return signing.Signer(salt=PORTAL_SALT).sign_object(
        {"c": str(request.company_id), "r": request.id}
    )


def lookup(token: str) -> tuple[str, int] | None:
    """(company id, request id) for a link token, across companies: the candidate
    opening it has no active company. Only one exact hash ever matches."""
    if ":" in token:  # signed by the portal; an emailed token is URL-safe base64
        try:
            data = signing.Signer(salt=PORTAL_SALT).unsign_object(token)
            return str(data["c"]), int(data["r"])
        except (signing.BadSignature, KeyError, TypeError, ValueError):
            return None
    with connection.cursor() as cursor:
        cursor.execute(
            f"SELECT company_id, id FROM {LOOKUP_FUNCTION}(%s)",  # noqa: S608 (constant)
            [hash_token(token)],
        )
        row = cursor.fetchone()
    return (str(row[0]), row[1]) if row else None


def start(request: AnswerRequest) -> AnswerRequest:
    if request.expired or request.status == AnswerRequest.Status.SUBMITTED:
        raise ClosedError
    if request.status == AnswerRequest.Status.INVITED:
        request.status = AnswerRequest.Status.STARTED
        request.started_at = timezone.now()
        request.save(update_fields=["status", "started_at"])
    return request


def answer_text(request: AnswerRequest, question: Question, text: str) -> Answer:
    start(request)
    if AnswerFormat.TEXT not in question.formats:
        raise FormatNotAllowedError
    if len(text) > question.max_chars:
        raise TooLongError
    previous = (
        Answer.objects.filter(request=request, question=question)
        .values_list("storage_key", flat=True)
        .first()
    )
    _forget_transcript(request, question)
    answer, _ = Answer.objects.update_or_create(
        request=request,
        question=question,
        defaults={
            "company_id": request.company_id,
            "question_text": question.text,
            "format": AnswerFormat.TEXT,
            "text": text,
            "storage_key": "",
            "content_type": "",
            "size": 0,
            "duration_seconds": 0,
            **_media_reset(Answer.MediaStatus.NONE),
        },
    )
    if previous:
        _discard_later(previous)
    return answer


def _forget_transcript(request: AnswerRequest, question: Question) -> None:
    """A new answer: the last one's transcript doesn't apply (its segments go with it)."""
    Transcript.objects.filter(answer__request=request, answer__question=question).delete()


def _media_reset(status: str) -> dict:
    """A new answer: whatever was made of the last one doesn't apply."""
    return {
        "media_status": status,
        "media_reason": "",
        "media_detail": "",
        "media_attempts": 0,
        "media_started_at": None,
        "media_renditions": [],
        "processed_at": None,
    }


def _discard_later(key: str) -> None:
    """Once the new answer is in, the old recording goes, with all that was made of it."""
    from answers import media

    def discard() -> None:
        media.discard(key)
        media.discard_derived(key)

    transaction.on_commit(discard)


class NoTakesLeftError(Exception):
    """Every take this question allows was already started."""


class TakeNotStartedError(Exception):
    """A recording arrived for a question nobody started a take of."""


def takes_used(request: AnswerRequest, question: Question) -> int:
    return int(request.takes.get(str(question.id), 0))


def _check_recordable(question: Question, fmt: str) -> None:
    if fmt not in question.formats or fmt == AnswerFormat.TEXT:
        raise FormatNotAllowedError


def start_take(request: AnswerRequest, question: Question, fmt: str) -> AnswerRequest:
    """Count a take as it starts, not when it's saved: a reload doesn't give it back."""
    _check_recordable(question, fmt)
    with transaction.atomic():
        request.takes = (
            AnswerRequest.objects.select_for_update()
            .values_list("takes", flat=True)
            .get(pk=request.pk)
        )
        start(request)
        used = takes_used(request, question)
        if used >= question.attempts:
            raise NoTakesLeftError
        request.takes = {**request.takes, str(question.id): used + 1}
        request.save(update_fields=["takes"])
    return request


def check_recording(
    request: AnswerRequest, question: Question, fmt: str, duration_seconds: int = 0
) -> None:
    """Before an upload, and before keeping it: the request is open, the format
    allowed, a take started, and the recording within the limit."""
    from answers import media

    start(request)
    _check_recordable(question, fmt)
    if not takes_used(request, question):
        raise TakeNotStartedError
    if duration_seconds > question.max_seconds + media.DURATION_GRACE_SECONDS:
        raise TooLongError


def answer_recording(
    request: AnswerRequest,
    question: Question,
    *,
    fmt: str,
    storage_key: str,
    content_type: str,
    size: int,
    duration_seconds: int,
) -> Answer:
    """Keep an uploaded recording as the answer. A new take replaces the last one."""

    check_recording(request, question, fmt, duration_seconds)
    previous = (
        Answer.objects.filter(request=request, question=question)
        .values_list("storage_key", flat=True)
        .first()
    )
    _forget_transcript(request, question)
    answer, _ = Answer.objects.update_or_create(
        request=request,
        question=question,
        defaults={
            "company_id": request.company_id,
            "question_text": question.text,
            "format": fmt,
            "text": "",
            "storage_key": storage_key,
            "content_type": content_type,
            "size": size,
            "duration_seconds": duration_seconds,
            **_media_reset(Answer.MediaStatus.PENDING),
        },
    )
    if previous and previous != storage_key:
        _discard_later(previous)
    schedule_processing(answer)
    return answer


def schedule_processing(answer: Answer) -> None:
    """Hand the recording to the `media` worker, once it's saved."""
    from answers.tasks import process_recording

    company_id, answer_id = str(answer.company_id), answer.id
    transaction.on_commit(lambda: process_recording.delay(company_id, answer_id))


# A run longer than the task's hard limit died with its worker.
STALE_AFTER = timedelta(minutes=75)
# A kick lost on the way (broker restart): the recording waits this long, then goes again.
LOST_AFTER = timedelta(minutes=10)


def recover_processing() -> int:
    """Recordings never processed, or whose worker died, go again (active company)."""
    now = timezone.now()
    lost = list(
        Answer.objects.exclude(storage_key="").filter(
            Q(media_status=Answer.MediaStatus.PENDING, updated_at__lt=now - LOST_AFTER)
            | Q(media_status=Answer.MediaStatus.PROCESSING, media_started_at__lt=now - STALE_AFTER)
        )
    )
    for answer in lost:
        schedule_processing(answer)
    return len(lost)


class MissingAnswersError(Exception):
    """Some questions have no answer yet."""


def submit(request: AnswerRequest) -> AnswerRequest:
    """Send the answers to the team. After this, the link only shows they were sent."""
    start(request)
    questions = set(
        Question.objects.filter(job_id=request.application.job_id).values_list("id", flat=True)
    )
    answered = set(request.answers.values_list("question_id", flat=True))
    if questions - answered:
        raise MissingAnswersError
    request.status = AnswerRequest.Status.SUBMITTED
    request.submitted_at = timezone.now()
    request.save(update_fields=["status", "submitted_at"])
    candidate = request.application.candidate
    emit(
        EventType.ANSWERS_SUBMITTED,
        entity_type="application",
        entity_id=request.application_id,
        label=candidate.full_name,
        payload={"job_id": str(request.application.job_id), "answers": len(answered)},
        # The candidate sent them: they have no account, the event names them.
        actor=SimpleNamespace(id=None, full_name=candidate.full_name),
    )
    return request


# Transcription, on the ml worker, once a recording's speech is ready.
TRANSCRIPT_STALE_AFTER = timedelta(minutes=45)


def schedule_transcription(answer: Answer) -> None:
    """Start the recording's transcript over, and hand it to the `ml` worker."""
    from answers.tasks import transcribe_answer

    TranscriptSegment.objects.filter(transcript__answer=answer).delete()
    Transcript.objects.update_or_create(
        answer=answer,
        defaults={
            "company_id": answer.company_id,
            "storage_key": answer.storage_key,
            "status": Transcript.Status.PENDING,
            "reason": "",
            "detail": "",
            "attempts": 0,
            "started_at": None,
            "language": "",
            "language_probability": None,
            "model": "",
            "text": "",
            "redacted": "",
            "redaction_version": 0,
            "transcribed_at": None,
        },
    )
    company_id, answer_id = str(answer.company_id), answer.id
    transaction.on_commit(lambda: transcribe_answer.delay(company_id, answer_id))


def recover_transcripts() -> int:
    """Transcripts never started, or whose worker died, go again (active company)."""
    from answers.tasks import transcribe_answer

    now = timezone.now()
    lost = list(
        Transcript.objects.filter(
            Q(status=Transcript.Status.PENDING, updated_at__lt=now - LOST_AFTER)
            | Q(status=Transcript.Status.PROCESSING, started_at__lt=now - TRANSCRIPT_STALE_AFTER)
        ).values_list("company_id", "answer_id")
    )
    for company_id, answer_id in lost:
        transaction.on_commit(lambda c=str(company_id), a=answer_id: transcribe_answer.delay(c, a))
    return len(lost) + recover_meanings()


def recover_meanings() -> int:
    """Transcripts without their meaning, or with an older model's, get it again."""
    from answers.tasks import embed_transcript
    from screening import embeddings

    missing = list(
        Transcript.objects.filter(
            status=Transcript.Status.READY, updated_at__lt=timezone.now() - LOST_AFTER
        )
        .exclude(embedding_model=embeddings.name())
        .values_list("company_id", "pk")
    )
    for company_id, transcript_id in missing:
        transaction.on_commit(
            lambda c=str(company_id), t=transcript_id: embed_transcript.delay(c, t)
        )
    return len(missing)
