"""Calibration: whether an interviewer scores harder or softer than the rest of the
panel, on the same candidates and the same competencies.

For every score someone sent, the consensus is the mean of what the others sent
for that candidate and that competency. The difference is the evidence; the mean
of an interviewer's differences is their deviation, with a 95% interval. Below a
minimum of candidates shared with others, there's no conclusion to draw.

It informs; it never adjusts a score.
"""

import math
from collections import defaultdict
from dataclasses import dataclass, field

from django.db.models import QuerySet

from scorecards.models import Scorecard

# Fewer candidates in common with the rest of the panel than this, and a difference
# is as likely to be the candidates as the interviewer.
MIN_SHARED = 5
Z95 = 1.96


@dataclass(frozen=True)
class Evidence:
    scorecard_id: int
    application_id: int
    job_id: str
    job_title: str
    candidate: str
    interview_title: str
    competency: str
    score: int
    consensus: float

    @property
    def difference(self) -> float:
        return self.score - self.consensus


@dataclass
class Deviation:
    n: int
    mean: float | None
    low: float | None
    high: float | None


@dataclass
class Interviewer:
    user_id: object
    name: str
    evidence: list[Evidence] = field(default_factory=list)

    @property
    def shared(self) -> int:
        return len({item.application_id for item in self.evidence})

    @property
    def needed(self) -> int:
        return max(0, MIN_SHARED - self.shared)

    @property
    def enough(self) -> bool:
        return self.needed == 0

    def deviation(self, competency: str | None = None) -> Deviation:
        values = [
            item.difference
            for item in self.evidence
            if competency is None or item.competency == competency
        ]
        return summarize(values)

    @property
    def competencies(self) -> list[str]:
        return sorted({item.competency for item in self.evidence})


def summarize(values: list[float]) -> Deviation:
    n = len(values)
    if n == 0:
        return Deviation(0, None, None, None)
    mean = sum(values) / n
    if n == 1:
        return Deviation(1, mean, None, None)
    variance = sum((value - mean) ** 2 for value in values) / (n - 1)
    margin = Z95 * math.sqrt(variance / n)
    return Deviation(n, mean, mean - margin, mean + margin)


def _candidate_label(application) -> str:
    from candidates import blind

    if blind.hidden(application):
        return blind.label(application, "es")
    return application.candidate.full_name


def interviewers(scorecards: QuerySet[Scorecard]) -> list[Interviewer]:
    """Everyone with sent scorecards among these, with each score's evidence."""
    sent = list(
        scorecards.filter(status=Scorecard.Status.SUBMITTED).select_related(
            "interview__application__candidate", "interview__application__job"
        )
    )
    # (application, competency) -> [(interviewer, score)]
    scores: dict[tuple[int, str], list[tuple[object, int]]] = defaultdict(list)
    for card in sent:
        for rating in card.ratings:
            if rating.get("score"):
                key = (card.interview.application_id, rating["name"])
                scores[key].append((card.interviewer_id, rating["score"]))

    people: dict[object, Interviewer] = {}
    for card in sent:
        person = people.setdefault(
            card.interviewer_id, Interviewer(card.interviewer_id, card.interviewer_name)
        )
        application = card.interview.application
        for rating in card.ratings:
            if not rating.get("score"):
                continue
            others = [
                score
                for who, score in scores[(application.id, rating["name"])]
                if who != card.interviewer_id
            ]
            if not others:
                continue
            person.evidence.append(
                Evidence(
                    scorecard_id=card.id,
                    application_id=application.id,
                    job_id=str(application.job_id),
                    job_title=application.job.title,
                    candidate=_candidate_label(application),
                    interview_title=card.interview.title,
                    competency=rating["name"],
                    score=rating["score"],
                    consensus=sum(others) / len(others),
                )
            )
    return sorted(people.values(), key=lambda person: person.name)
