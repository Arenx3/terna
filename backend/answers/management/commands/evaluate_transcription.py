"""Check the transcription with the real local model.

    docker compose run --rm worker-ml python manage.py evaluate_transcription
    ... evaluate_transcription --summary report.md --minutes 2 --limit 120

A Spanish and an English answer must come back in their language, with most of
their words and word times that make sense; and two minutes of speech must take
less than `--limit` seconds. Exits with an error when any of that fails.
"""

import time
import unicodedata

from django.core.management.base import BaseCommand, CommandError

from answers import transcription
from answers.evaluation import SAMPLES

KEYWORD_FLOOR = 0.6


def _folded(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.lower())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def _timed_words(result: transcription.Result) -> bool:
    """Every word inside the audio, in order, and inside its segment."""
    last = 0.0
    for segment in result.segments:
        for word in segment.words:
            if word.start < last - 0.01 or word.end < word.start:
                return False
            if word.start < segment.start - 0.5 or word.end > segment.end + 0.5:
                return False
            last = word.start
    return last <= result.duration + 0.5


class Command(BaseCommand):
    help = "Evaluate the transcription with the real model."

    def add_arguments(self, parser) -> None:
        parser.add_argument("--summary", help="Write the Markdown report to this file.")
        parser.add_argument("--minutes", type=float, default=2, help="Length of the timed run.")
        parser.add_argument(
            "--limit", type=float, default=120, help="Seconds the timed run may take."
        )

    def handle(self, *args, **options) -> None:
        import numpy
        from faster_whisper import decode_audio

        transcription.load()
        rows = []
        failures = []
        for sample in SAMPLES:
            started = time.monotonic()
            result = transcription.transcribe(sample.audio)
            seconds = time.monotonic() - started
            heard = _folded(" ".join(segment.text for segment in result.segments))
            found = [word for word in sample.keywords if _folded(word) in heard]
            recall = len(found) / len(sample.keywords)
            timed = _timed_words(result)
            ok = result.language == sample.language and recall >= KEYWORD_FLOOR and timed
            if not ok:
                failures.append(sample.language)
            rows.append(
                f"| {sample.language} | {result.language} ({result.language_probability:.2f})"
                f" | {recall:.0%} | {'yes' if timed else 'no'} | {seconds:.1f} s"
                f" | {'pass' if ok else 'FAIL'} |"
            )

        # The timed run: the Spanish answer, over and over, for `--minutes`.
        audio = decode_audio(str(SAMPLES[0].audio), sampling_rate=transcription.SAMPLE_RATE)
        length = int(options["minutes"] * 60 * transcription.SAMPLE_RATE)
        repeated = numpy.tile(audio, length // len(audio) + 1)[:length]
        started = time.monotonic()
        long_result = transcription.transcribe(repeated)
        took = time.monotonic() - started
        fast = took < options["limit"] and long_result.language == SAMPLES[0].language
        if not fast:
            failures.append("timing")

        text = "\n".join(
            [
                f"## Transcription ({transcription.name()})",
                "",
                "| Sample | Heard as | Keywords | Word times | Took | |",
                "|---|---|---|---|---|---|",
                *rows,
                "",
                f"{options['minutes']:g} minutes of speech took {took:.0f} s"
                f" (limit {options['limit']:.0f} s): {'pass' if fast else 'FAIL'}.",
                "",
            ]
        )
        self.stdout.write(text)
        if options["summary"]:
            with open(options["summary"], "w", encoding="utf-8") as report:
                report.write(text)
        if failures:
            raise CommandError(f"Transcription below its floor: {', '.join(failures)}")
