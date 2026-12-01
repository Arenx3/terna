"""Clips: a stretch of a recorded answer that a recruiter shares with the job's team.

The link carries the clip and its company, signed so it can't be guessed or edited.
Opening it needs what the candidate's profile needs: being in that company, as
someone who may see that candidate. A clip expires; after that it says so, and
shows nothing.
"""

from datetime import timedelta

from django.core import signing
from django.db import transaction
from django.utils import timezone

from answers.models import Answer, Clip
from candidates.models import Application
from events.models import EventType
from events.outbox import emit

SALT = "answers.clip"
DAYS = (1, 7, 30)
MIN_SECONDS = 1.0
MAX_SECONDS = 180.0
# A recording's real length can run a little past the one stored, in whole seconds.
GRACE_SECONDS = 1.0


class ClipError(ValueError):
    """A stretch that can't be a clip; `code` says why."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def token(clip: Clip) -> str:
    return signing.dumps({"c": str(clip.company_id), "k": str(clip.id)}, salt=SALT)


def read(value: str) -> tuple[str, str] | None:
    """The company and clip a link names, if it's one Terna signed."""
    try:
        data = signing.loads(value, salt=SALT)
        return str(data["c"]), str(data["k"])
    except (signing.BadSignature, KeyError, TypeError):
        return None


def path(clip: Clip) -> str:
    return f"/clips/{token(clip)}"


def create(application: Application, answer: Answer, start: float, end: float, days: int, user):
    """Cut a clip from a processed recording, and note who shared it."""
    if not answer.storage_key or answer.media_status != Answer.MediaStatus.READY:
        raise ClipError("clip_not_ready")
    start, end = round(start, 2), round(end, 2)
    length = round(end - start, 2)  # 1.64 - 0.64 is 0.9999… in floating point
    if start < 0 or end > answer.duration_seconds + GRACE_SECONDS:
        raise ClipError("clip_out_of_range")
    if not MIN_SECONDS <= length <= MAX_SECONDS:
        raise ClipError("clip_length")
    if days not in DAYS:
        raise ClipError("clip_expiry")

    with transaction.atomic():
        clip = Clip.objects.create(
            answer=answer,
            storage_key=answer.storage_key,
            start=start,
            end=end,
            created_by=user,
            created_by_name=user.full_name,
            expires_at=timezone.now() + timedelta(days=days),
        )
        emit(
            EventType.CLIP_CREATED,
            entity_type="clip",
            entity_id=clip.id,
            label=application.candidate.full_name,
            payload={
                "application_id": application.id,
                "job_id": str(application.job_id),
                "question": answer.question_text,
                "start": start,
                "end": end,
                "expires_at": clip.expires_at,
            },
        )
    return clip


def viewed(clip: Clip, application: Application) -> None:
    emit(
        EventType.CLIP_VIEWED,
        entity_type="clip",
        entity_id=clip.id,
        label=application.candidate.full_name,
        payload={"application_id": application.id, "job_id": str(application.job_id)},
    )
