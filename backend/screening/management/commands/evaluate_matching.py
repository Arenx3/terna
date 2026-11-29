"""Measure the matching against the labeled set, with the real local model.

    docker compose run --rm worker-ml python manage.py evaluate_matching
    ... evaluate_matching --summary report.md --cases corrections.jsonl

Exits with an error when a metric falls below its floor. `--semantic-low` and
friends try other thresholds without editing code; CI uses them to check that a
worse threshold really fails.
"""

from django.core.management.base import BaseCommand, CommandError

from screening import embeddings, matching
from screening.evaluation import run


class Command(BaseCommand):
    help = "Evaluate the requirement matching against the labeled set."

    def add_arguments(self, parser) -> None:
        parser.add_argument("--summary", help="Write the Markdown report to this file.")
        parser.add_argument("--cases", help="Add labeled cases from export_screening_cases.")
        parser.add_argument("--semantic-low", type=float)
        parser.add_argument("--semantic-high", type=float)
        parser.add_argument("--semantic-support", type=float)

    def handle(self, *args, **options) -> None:
        for option, name in (
            ("semantic_low", "SEMANTIC_LOW"),
            ("semantic_high", "SEMANTIC_HIGH"),
            ("semantic_support", "SEMANTIC_SUPPORT"),
        ):
            if options[option] is not None:
                setattr(matching, name, options[option])
        extra = run.load_cases(options["cases"]) if options["cases"] else []
        outcomes = run.evaluate(embeddings.encode, extra)
        scores = run.metrics(outcomes)
        text = run.report(outcomes, scores)
        self.stdout.write(text)
        if options["summary"]:
            with open(options["summary"], "w", encoding="utf-8") as handle:
                handle.write(text)
        problems = run.failures(scores)
        if problems:
            raise CommandError("The matching got worse: " + "; ".join(problems))
