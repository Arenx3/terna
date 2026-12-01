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
from celery.signals import worker_ready
from django.contrib.postgres.search import SearchVector
from django.db import transaction
from django.utils import timezone

from answers import media, processing, search, services, transcription
from answers.models import Answer, Transcript, TranscriptSegment
from jobs.models import AnswerFormat
from screening import embeddings, redaction
from screening.models import Section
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
    speech: bool = False,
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
        if status == Status.READY and speech:
            services.schedule_transcription(row)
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

    if not finish(
        Status.READY, renditions=renditions, duration=info.duration, speech=info.has_audio
    ):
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


# Transcription, on the `ml` worker.

Said = Transcript.Status
TRANSCRIPT_SOFT_LIMIT = 30 * 60
TRANSCRIPT_HARD_LIMIT = TRANSCRIPT_SOFT_LIMIT + 120


def _claim_transcript(company_id: str, answer_id: int) -> tuple[int, str, str] | None:
    with tenant_context(company_id):
        row = (
            Transcript.objects.select_for_update(of=("self",))
            .select_related("answer__request__application__candidate")
            .filter(answer_id=answer_id)
            .first()
        )
        if row is None or row.answer.storage_key != row.storage_key:
            return None  # gone, or a new take is on its way
        abandoned = (
            row.status == Said.PROCESSING
            and row.started_at is not None
            and row.started_at < timezone.now() - services.TRANSCRIPT_STALE_AFTER
        )
        if row.status != Said.PENDING and not abandoned:
            return None
        if abandoned and row.attempts >= MAX_ATTEMPTS:
            row.status = Said.FAILED
            row.reason = Transcript.Reason.ERROR
            row.detail = f"Stopped before finishing {row.attempts} times"
            row.save(update_fields=["status", "reason", "detail"])
            return None
        row.status = Said.PROCESSING
        row.attempts += 1
        row.started_at = timezone.now()
        row.save(update_fields=["status", "attempts", "started_at"])
        return row.attempts, row.storage_key, row.answer.request.application.candidate.full_name


def _finish_transcript(
    company_id: str,
    answer_id: int,
    attempt: int,
    key: str,
    status: str,
    *,
    reason: str = "",
    detail: str = "",
    result: transcription.Result | None = None,
    passages: list[dict] | None = None,
) -> bool:
    """Write this run's transcript, unless the recording or the run changed since."""
    with tenant_context(company_id):
        row = (
            Transcript.objects.select_for_update(of=("self",))
            .select_related("answer")
            .filter(answer_id=answer_id)
            .first()
        )
        if (
            row is None
            or row.storage_key != key
            or row.answer.storage_key != key
            or row.attempts != attempt
            or row.status != Said.PROCESSING
        ):
            return False
        row.status = status
        row.reason = reason
        row.detail = detail[:500]
        if status == Said.READY and result is not None:
            passages = passages or []
            TranscriptSegment.objects.filter(transcript=row).delete()
            TranscriptSegment.objects.bulk_create(
                TranscriptSegment(
                    company_id=company_id,
                    transcript=row,
                    position=position,
                    start=segment.start,
                    end=segment.end,
                    text=segment.text,
                    redacted=passage["redacted"],
                    redactions=passage["redactions"],
                    confidence=segment.confidence,
                    words=[[w.start, w.end, w.text, w.probability] for w in segment.words],
                )
                for position, (segment, passage) in enumerate(
                    zip(result.segments, passages, strict=True)
                )
            )
            row.language = result.language
            row.language_probability = result.language_probability
            row.model = transcription.name()
            row.text = " ".join(segment.text for segment in result.segments)
            row.redacted = " ".join(passage["redacted"] for passage in passages)
            row.redaction_version = redaction.VERSION
            row.transcribed_at = timezone.now()
            row.search_config = search.config_for(result.language)
            row.embedding_model = ""
        row.save()
        if status == Said.READY and result is not None:
            # Searchable by its words now; by its meaning once the ml worker gives it one.
            TranscriptSegment.objects.filter(transcript=row).update(
                search=SearchVector("redacted", config=row.search_config)
            )
            transaction.on_commit(lambda: embed_transcript.delay(company_id, row.pk))
        return True


def _redacted(result: transcription.Result, full_name: str) -> list[dict]:
    """Before any AI reads it, the transcript loses its personal data, like a résumé.
    Spoken answers sound like a résumé's summary: who I am, where I live, my age."""
    passages = [{"text": segment.text, "section": Section.SUMMARY} for segment in result.segments]
    if passages:
        language = result.language if result.language in transcription.PREFERRED else None
        redaction.redact(passages, full_name, language)
    return passages


@shared_task(
    ignore_result=True, soft_time_limit=TRANSCRIPT_SOFT_LIMIT, time_limit=TRANSCRIPT_HARD_LIMIT
)
def transcribe_answer(company_id: str, answer_id: int, retry: int = 0) -> str:
    """Transcribe a recording's speech, word by word. Safe to run twice: only a pending
    transcript is worked on, and a replaced recording's run is thrown away."""
    claim = _claim_transcript(company_id, answer_id)
    if claim is None:
        return "skipped"
    attempt, key, full_name = claim
    finish = partial(_finish_transcript, company_id, answer_id, attempt, key)

    try:
        with tempfile.TemporaryDirectory(prefix="speech-") as folder:
            speech = Path(folder) / media.SPEECH
            media.download(media.derived_prefix(key) + media.SPEECH, speech)
            result = transcription.transcribe(speech)
        passages = _redacted(result, full_name)
    except transcription.TranscriptionError as exc:
        finish(Said.FAILED, reason=exc.reason, detail=exc.detail)
        return Said.FAILED
    except (BotoCoreError, ClientError) as exc:
        detail = f"{type(exc).__name__}: {exc}"
        if retry >= STORAGE_RETRIES:
            finish(Said.FAILED, reason=Transcript.Reason.STORAGE, detail=detail)
            return Said.FAILED
        _retry_transcript_later(company_id, answer_id, attempt, retry, detail)
        return "retrying"
    except SoftTimeLimitExceeded:
        finish(Said.FAILED, reason=Transcript.Reason.TIMEOUT, detail="Took too long to transcribe")
        return Said.FAILED
    except Exception as exc:
        logger.exception("Answer %s could not be transcribed", answer_id)
        finish(Said.FAILED, reason=Transcript.Reason.ERROR, detail=f"{type(exc).__name__}: {exc}")
        return Said.FAILED

    if not finish(Said.READY, result=result, passages=passages):
        return "skipped"
    return Said.READY


def _retry_transcript_later(
    company_id: str, answer_id: int, attempt: int, retry: int, detail: str
) -> None:
    with tenant_context(company_id):
        updated = Transcript.objects.filter(
            answer_id=answer_id, attempts=attempt, status=Said.PROCESSING
        ).update(status=Said.PENDING, reason=Transcript.Reason.STORAGE, detail=detail[:500])
        if updated:
            transaction.on_commit(
                lambda: transcribe_answer.apply_async(
                    (company_id, answer_id), {"retry": retry + 1}, countdown=30 * 2**retry
                )
            )


@shared_task(ignore_result=True)
def recover_transcripts() -> int:
    """Every few minutes: transcripts never started, or whose worker died, go again."""
    total = 0
    for company_id in all_company_ids():
        with tenant_context(company_id):
            total += services.recover_transcripts()
    return total


@shared_task(ignore_result=True)
def embed_transcript(company_id: str, transcript_id: int) -> str:
    """Give each stretch of a transcript its meaning (from the redacted text), to find
    it by what it says in other words. Safe to repeat; a replaced recording's run is
    thrown away."""
    model = embeddings.name()
    with tenant_context(company_id):
        transcript = Transcript.objects.filter(pk=transcript_id, status=Said.READY).first()
        if transcript is None or transcript.embedding_model == model:
            return "skipped"
        key = transcript.storage_key
        segments = list(TranscriptSegment.objects.filter(transcript=transcript).only("redacted"))

    vectors = embeddings.encode([segment.redacted for segment in segments])

    with tenant_context(company_id):
        row = (
            Transcript.objects.select_for_update()
            .filter(pk=transcript_id, status=Said.READY, storage_key=key)
            .first()
        )
        current = set(
            TranscriptSegment.objects.filter(transcript_id=transcript_id).values_list(
                "pk", flat=True
            )
        )
        if row is None or current != {segment.pk for segment in segments}:
            return "skipped"
        for segment, vector in zip(segments, vectors, strict=True):
            segment.embedding = vector
        TranscriptSegment.objects.bulk_update(segments, ["embedding"])
        row.embedding_model = model
        row.save(update_fields=["embedding_model"])
    return "embedded"


@shared_task(ignore_result=True)
def embed_query(query: str) -> None:
    """A search's meaning, for the API to compare answers with: it can't run the model."""
    [vector] = embeddings.encode([query])
    search.store_vector(query, vector)


@shared_task(ignore_result=True)
def load_transcription_model() -> None:
    """On the ml worker's start: load Whisper (downloading it the first time), so the
    first answer doesn't wait for it. Offline, the first transcription tries again."""
    try:
        transcription.load()
    except Exception:
        logger.warning("Couldn't load the transcription model yet", exc_info=True)


@worker_ready.connect
def _load_transcription_model_on_ml_worker(sender, **kwargs) -> None:
    queues = {queue.name for queue in sender.app.amqp.queues.consume_from.values()}
    if "ml" in queues:
        load_transcription_model.delay()
