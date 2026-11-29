"""Spoken answers to check the transcription with the real model.

Both were synthesized from `es.txt` and `en.txt` with espeak-ng (voices `es-419` and
`en-us`, 150 words a minute), then saved like the speech the media worker makes: FLAC,
mono, 16 kHz. A synthetic voice is harder to understand than a person: a model that
gets these right does at least as well with candidates. Nobody's voice is in the
repository.
"""

from dataclasses import dataclass
from pathlib import Path

FOLDER = Path(__file__).parent


@dataclass(frozen=True)
class Sample:
    language: str
    audio: Path
    # Words the transcript must have; even `tiny` hears most of them.
    keywords: tuple[str, ...]


SAMPLES = (
    Sample(
        "es",
        FOLDER / "es.flac",
        ("invitación", "trabajo", "proceso", "sistema", "tiempo real", "equipo", "producto"),
    ),
    Sample(
        "en",
        FOLDER / "en.flac",
        ("invitation", "pipeline", "streaming", "kubernetes", "python", "team", "product"),
    ),
)
