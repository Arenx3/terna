"""The figures, read from the projected tables. What each one counts:

- **Applications**: received in the period.
- **Time to hire**: from applying to being hired, for those hired in the period.
- **Funnel**: of the period's applications, how many reached each stage (or a
  later one), and the share of the previous stage's that did.
- **Time in each stage**: visits that ended in the period, by the stage's kind.
- **Sources**: the period's applications by where they came from, how many got
  to an interview and how many were hired.
- **Answers by format**: questions asked in the period that allowed the format,
  how many of those were answered (in any format), and how many in that one.
"""

from dataclasses import dataclass
from datetime import datetime

from django.db.models import (
    Aggregate,
    Count,
    DurationField,
    ExpressionWrapper,
    F,
    FloatField,
    Q,
    QuerySet,
)
from django.db.models.functions import Extract

from analytics.models import FUNNEL, ApplicationFact, QuestionAsk, StageVisit
from jobs.models import AnswerFormat

DAY = 86400.0
# The stages a candidate waits in; hired and rejected are where they end.
WAITING_STAGES = FUNNEL[:-1]


class Percentile(Aggregate):
    """PostgreSQL's continuous percentile, the one spreadsheets call PERCENTILE.INC."""

    function = "percentile_cont"
    template = "%(function)s(%(fraction)s) WITHIN GROUP (ORDER BY %(expressions)s)"
    output_field = FloatField()

    def __init__(self, expression, fraction: float, **extra):
        # A constant of ours, never input: rendered into the SQL as a number.
        super().__init__(expression, fraction=float(fraction), **extra)


def _seconds(end: str, start: str) -> Extract:
    return Extract(ExpressionWrapper(F(end) - F(start), output_field=DurationField()), "epoch")


def _days(value: float | None) -> float | None:
    return None if value is None else round(value / DAY, 1)


@dataclass
class Scope:
    facts: QuerySet[ApplicationFact]
    visits: QuerySet[StageVisit]
    asks: QuerySet[QuestionAsk]
    since: datetime
    until: datetime


def figures(scope: Scope) -> dict:
    period = {"since": scope.since, "until": scope.until}
    cohort = scope.facts.filter(submitted_at__gte=scope.since, submitted_at__lt=scope.until)
    hired = scope.facts.filter(hired_at__gte=scope.since, hired_at__lt=scope.until)
    to_hire = hired.aggregate(
        n=Count("pk"),
        median=Percentile(_seconds("hired_at", "submitted_at"), 0.5),
        p75=Percentile(_seconds("hired_at", "submitted_at"), 0.75),
    )

    reached = cohort.aggregate(
        **{kind: Count("pk", filter=Q(furthest__gte=index)) for index, kind in enumerate(FUNNEL)}
    )
    funnel = []
    for index, kind in enumerate(FUNNEL):
        previous = reached[FUNNEL[index - 1]] if index else None
        funnel.append(
            {
                "kind": kind,
                "reached": reached[kind],
                "conversion": round(reached[kind] / previous, 3) if previous else None,
            }
        )

    ended = scope.visits.filter(
        left_at__gte=scope.since, left_at__lt=scope.until, kind__in=WAITING_STAGES
    )
    by_kind = {
        row["kind"]: row
        for row in ended.values("kind").annotate(
            n=Count("pk"),
            median=Percentile(_seconds("left_at", "entered_at"), 0.5),
            p75=Percentile(_seconds("left_at", "entered_at"), 0.75),
        )
    }
    stages = [
        {
            "kind": kind,
            "n": by_kind.get(kind, {}).get("n", 0),
            "median_days": _days(by_kind.get(kind, {}).get("median")),
            "p75_days": _days(by_kind.get(kind, {}).get("p75")),
        }
        for kind in WAITING_STAGES
    ]

    sources = list(
        cohort.values("source")
        .annotate(
            applications=Count("pk"),
            interviews=Count("pk", filter=Q(furthest__gte=FUNNEL.index("interview"))),
            hires=Count("pk", filter=Q(hired_at__isnull=False)),
        )
        .order_by("-applications", "source")
    )

    asked = scope.asks.filter(asked_at__gte=scope.since, asked_at__lt=scope.until)
    formats = []
    for answer_format in AnswerFormat.values:
        offered = asked.filter(formats__contains=[answer_format])
        counts = offered.aggregate(
            offered=Count("pk"), answered=Count("pk", filter=Q(answered_at__isnull=False))
        )
        formats.append(
            {
                "format": answer_format,
                "offered": counts["offered"],
                "answered": counts["answered"],
                "chosen": asked.filter(answered_format=answer_format).count(),
            }
        )

    return {
        "period": period,
        "applications": reached[FUNNEL[0]],
        "hires": to_hire["n"],
        "time_to_hire": {
            "n": to_hire["n"],
            "median_days": _days(to_hire["median"]),
            "p75_days": _days(to_hire["p75"]),
        },
        "funnel": funnel,
        "stages": stages,
        "sources": sources,
        "formats": formats,
    }
