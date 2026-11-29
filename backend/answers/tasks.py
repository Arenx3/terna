"""Recordings, after they're saved: processed once on the `media` worker.

A run claims the answer in one short transaction, works on a copy in a temporary
folder outside any transaction, then writes the result in another, only if the
answer still holds the same recording. Nothing is raised out of the task: every
outcome ends as a status with its reason, and the worker moves on.
"""

import logging
import tempfile
from functools import partial
from pathlib import Path

from botocore.exceptions import BotoCoreError, ClientError
from celery import shared_task
from celery.exceptions import SoftTimeLimitExceeded
from django.db import transaction
from django.utils import timezone

from answers import media, processing, services
from answers.models import Answer
from jobs.models import AnswerFormat
from tenancy.context import all_company_ids, tenant_context

logger = logging.getLogger(__name__)

Status = Answer.MediaStatus
Reason = Answer.MediaReason
# Storage hiccups are retried, with a growing delay, before giving up.
STORAGE_RETRIES = 3
# Runs cut off with their worker: after this many, it's failed.
MAX_ATTEMPTS = 3
# FFmpeg gets a minute plus three times the recording; the task, an hour at most.
SOFT_LIMIT = 60 * 60
HARD_LIMIT = SOFT_LIMIT + 120


@shared_task(ignore_result=True)
def abort_stale_recording_uploads() -> int:
    """Hourly: drop the parts of recording uploads that can't resume any more, so none
    lives past a day."""
    return media.abort_stale_uploads()


def _claim(company_id: str, answer_id: int) -> tuple[int, str, str, int] | None:
    with tenant_context(company_id):
        row = (
            Answer.objects.select_for_update(of=("self",))
            .select_related("question")
            .filter(pk=answer_id)
            .exclude(storage_key="")
            .first()
        )
        if row is None:
            return None
        abandoned = (
            row.media_status == Status.PROCESSING
            and row.media_started_at is not None
            and row.media_started_at < timezone.now() - services.STALE_AFTER
        )
        if row.media_status != Status.PENDING and not abandoned:
            return None  # processed already, or being processed right now
        if abandoned and row.media_attempts >= MAX_ATTEMPTS:
            row.media_status = Status.FAILED
            row.media_reason = Reason.ERROR
            row.media_detail = f"Stopped before finishing {row.media_attempts} times"
            row.save(update_fields=["media_status", "media_reason", "media_detail"])
            return None
        row.media_status = Status.PROCESSING
        row.media_attempts += 1
        row.media_started_at = timezone.now()
        row.save(update_fields=["media_status", "media_attempts", "media_started_at"])
        limit = row.question.max_seconds if row.question else 0
        return row.media_attempts, row.storage_key, row.format, limit


def _finish(
    company_id: str,
    answer_id: int,
    attempt: int,
    key: str,
    status: str,
    *,
    reason: str = "",
    detail: str = "",
    renditions: list[processing.Rendition] | None = None,
    duration: float = 0,
) -> bool:
    """Write this run's result, unless the answer changed since (a new take, a newer run)."""
    with tenant_context(company_id):
        row = Answer.objects.select_for_update().filter(pk=answer_id).first()
        if (
            row is None
            or row.storage_key != key
            or row.media_attempts != attempt
            or row.media_status != Status.PROCESSING
        ):
            return False
        row.media_status = status
        row.media_reason = reason
        row.media_detail = detail[:500]
        fields = ["media_status", "media_reason", "media_detail"]
        if status == Status.READY:
            row.media_renditions = [
                {"width": r.width, "height": r.height} for r in renditions or []
            ]
            row.duration_seconds = max(1, round(duration))
            row.processed_at = timezone.now()
            fields += ["media_renditions", "duration_seconds", "processed_at"]
        row.save(update_fields=fields)
        return True


def _make(source: Path, out: Path, fmt: str, limit: int) -> tuple[processing.Probe, list]:
    """Everything the answer needs, into `out`."""
    info = processing.probe(source)
    if limit and info.duration > limit + media.DURATION_GRACE_SECONDS:
        raise processing.ProcessingError(
            Reason.TOO_LONG, f"{info.duration:.0f} s, the question allows {limit} s"
        )
    timeout = 60 + info.duration * 3
    renditions: list = []
    if fmt == AnswerFormat.VIDEO:
        if not info.has_video:
            raise processing.ProcessingError(Reason.NO_VIDEO, "The file has no picture")
        renditions = processing.hls(source, out / media.HLS_FOLDER, info, timeout)
        processing.thumbnail(source, out / media.THUMBNAIL, info, timeout)
    elif not info.has_audio:
        raise processing.ProcessingError(Reason.NO_AUDIO, "The file has no sound")
    else:
        processing.playable_audio(source, out / media.VOICE, timeout)
    if info.has_audio:
        processing.speech(source, out / media.SPEECH, timeout)
    return info, renditions


@shared_task(ignore_result=True, soft_time_limit=SOFT_LIMIT, time_limit=HARD_LIMIT)
def process_recording(company_id: str, answer_id: int, retry: int = 0) -> str:
    """Make a recording ready to watch and to transcribe. Safe to run twice: only a
    pending answer is processed, and its files land in the same place each time."""
    claim = _claim(company_id, answer_id)
    if claim is None:
        return "skipped"
    attempt, key, fmt, limit = claim
    finish = partial(_finish, company_id, answer_id, attempt, key)

    try:
        with tempfile.TemporaryDirectory(prefix="answer-") as folder:
            work = Path(folder)
            source = work / f"source.{key.rsplit('.', 1)[-1]}"
            out = work / "out"
            out.mkdir()
            media.download(key, source)
            info, renditions = _make(source, out, fmt, limit)
            media.discard_derived(key)  # a run cut short may have left some behind
            media.upload_folder(out, media.derived_prefix(key))
    except processing.ProcessingError as exc:
        _quietly(media.discard_derived, key)
        finish(Status.FAILED, reason=exc.reason, detail=exc.detail)
        return Status.FAILED
    except (BotoCoreError, ClientError) as exc:
        detail = f"{type(exc).__name__}: {exc}"
        if retry >= STORAGE_RETRIES:
            finish(Status.FAILED, reason=Reason.STORAGE, detail=detail)
            return Status.FAILED
        _retry_later(company_id, answer_id, attempt, retry, detail)
        return "retrying"
    except SoftTimeLimitExceeded:
        _quietly(media.discard_derived, key)
        finish(Status.FAILED, reason=Reason.TIMEOUT, detail="Took too long to process")
        return Status.FAILED
    except Exception as exc:
        logger.exception("Recording %s could not be processed", answer_id)
        _quietly(media.discard_derived, key)
        finish(Status.FAILED, reason=Reason.ERROR, detail=f"{type(exc).__name__}: {exc}")
        return Status.FAILED

    if not finish(Status.READY, renditions=renditions, duration=info.duration):
        # A new take replaced this one meanwhile: what was made of it goes too.
        _quietly(media.discard_derived, key)
        return "skipped"
    return Status.READY


def _quietly(action, *args) -> None:
    """Tidying up after a failure mustn't turn into another failure."""
    try:
        action(*args)
    except Exception:
        logger.warning("Couldn't tidy up after a recording", exc_info=True)


def _retry_later(company_id: str, answer_id: int, attempt: int, retry: int, detail: str) -> None:
    """Back to pending, with the reason, and another try in 30 s, 1 min, 2 min."""
    with tenant_context(company_id):
        updated = Answer.objects.filter(
            pk=answer_id, media_attempts=attempt, media_status=Status.PROCESSING
        ).update(
            media_status=Status.PENDING, media_reason=Reason.STORAGE, media_detail=detail[:500]
        )
        if updated:
            transaction.on_commit(
                lambda: process_recording.apply_async(
                    (company_id, answer_id), {"retry": retry + 1}, countdown=30 * 2**retry
                )
            )


@shared_task(ignore_result=True)
def recover_recordings() -> int:
    """Every few minutes: recordings never processed, or whose worker died, go again."""
    total = 0
    for company_id in all_company_ids():
        with tenant_context(company_id):
            total += services.recover_processing()
    return total
