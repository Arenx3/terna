"""Whisper, locally: faster-whisper (CTranslate2, int8) on the ml worker's CPU.

The model is downloaded once from Hugging Face into the `/models` volume; after
that it's read from disk only, and no transcription reaches the network. Its size
is a setting (`TRANSCRIPTION_MODEL`): `small` by default, `tiny` in CI.

Only the ml worker imports the model (`uv` group `speech`); the tests use a
stand-in for `transcribe`.
"""

import logging
import math
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path

from django.conf import settings

logger = logging.getLogger(__name__)

# The languages Terna speaks. Whisper picks among ~100; a short answer in Spanish can
# sound like Portuguese or Galician to it, so these win unless it's sure.
PREFERRED = ("es", "en")
SURE = 0.8
SAMPLE_RATE = 16_000


class TranscriptionError(Exception):
    """The audio couldn't be read, or the model couldn't load: `reason` says which."""

    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(detail or reason)
        self.reason = reason
        self.detail = detail


@dataclass(frozen=True)
class Word:
    start: float
    end: float
    text: str
    probability: float


@dataclass(frozen=True)
class Segment:
    start: float
    end: float
    text: str
    confidence: float
    words: list[Word] = field(default_factory=list)


@dataclass(frozen=True)
class Result:
    language: str
    language_probability: float
    duration: float
    segments: list[Segment]


def name() -> str:
    """Stored with each transcript: what made it."""
    return settings.TRANSCRIPTION_MODEL


@cache
def _model():
    import onnxruntime
    from faster_whisper import WhisperModel

    # Its voice detection runs on ONNX Runtime, which reports usage unless told not to
    # (the image sets ORT_DISABLE_TELEMETRY too, before anything loads).
    onnxruntime.disable_telemetry_events()

    options = {
        "device": "cpu",
        "compute_type": settings.TRANSCRIPTION_COMPUTE_TYPE,
        "cpu_threads": settings.TRANSCRIPTION_THREADS,
        "revision": settings.TRANSCRIPTION_MODEL_REVISION or None,
    }
    try:
        return WhisperModel(settings.TRANSCRIPTION_MODEL, local_files_only=True, **options)
    except Exception:  # not on disk yet: the only time it reaches the network
        logger.info("Downloading %s, once, into the model cache", settings.TRANSCRIPTION_MODEL)
        return WhisperModel(settings.TRANSCRIPTION_MODEL, **options)


def load() -> None:
    """Have the model ready (downloading it if needed) before the first transcription."""
    _model()


def _language(model, audio) -> tuple[str, float]:
    """The language Whisper hears, unless it's unsure and Spanish or English is close."""
    language, probability, ranked = model.detect_language(audio)
    if language in PREFERRED or probability >= SURE:
        return language, probability
    preferred = [(code, p) for code, p in ranked if code in PREFERRED]
    return max(preferred, key=lambda pair: pair[1]) if preferred else (language, probability)


def _confidence(avg_logprob: float) -> float:
    return round(min(1.0, max(0.0, math.exp(avg_logprob))), 3)


def transcribe(audio: Path | object) -> Result:
    """Segments and words with their times, and the language they were said in.
    `audio` is a file (anything FFmpeg reads) or 16 kHz mono samples."""
    try:
        model = _model()
    except Exception as exc:
        raise TranscriptionError("model", f"{type(exc).__name__}: {exc}") from exc
    from faster_whisper import decode_audio

    try:
        samples = (
            decode_audio(str(audio), sampling_rate=SAMPLE_RATE)
            if isinstance(audio, Path)
            else audio
        )
    except Exception as exc:
        raise TranscriptionError("unreadable", f"{type(exc).__name__}: {exc}") from exc
    duration = len(samples) / SAMPLE_RATE
    if duration < 0.1:
        return Result(language="", language_probability=0.0, duration=duration, segments=[])

    language, probability = _language(model, samples)
    pieces, _ = model.transcribe(
        samples,
        language=language,
        word_timestamps=True,
        vad_filter=True,
        beam_size=settings.TRANSCRIPTION_BEAM_SIZE,
        # Each stretch on its own: one misheard phrase doesn't echo through the rest.
        condition_on_previous_text=False,
    )
    segments = []
    for piece in pieces:  # a generator: the decoding happens here
        text = piece.text.strip()
        if not text:
            continue
        segments.append(
            Segment(
                start=round(piece.start, 2),
                end=round(piece.end, 2),
                text=text,
                confidence=_confidence(piece.avg_logprob),
                words=[
                    Word(
                        start=round(word.start, 2),
                        end=round(word.end, 2),
                        text=word.word.strip(),
                        probability=round(word.probability, 3),
                    )
                    for word in piece.words or []
                    if word.word.strip()
                ],
            )
        )
    if not segments:  # nothing said: no language to speak of
        return Result(language="", language_probability=0.0, duration=duration, segments=[])
    return Result(
        language=language,
        language_probability=round(probability, 3),
        duration=duration,
        segments=segments,
    )
