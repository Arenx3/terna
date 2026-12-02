"""Scorecards: each interviewer judges alone, in writing, before reading anyone else.

A person on an interview's panel who hasn't sent their scorecard for it sees no one
else's on that candidate; the API enforces it, not the screen. A sent scorecard is
closed; correcting it later keeps the earlier version, with the reason.
"""

import copy
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from django.db import transaction
from django.db.models import Count, OuterRef, Q, Subquery
from django.db.models.functions import Coalesce
from django.utils import timezone

from accounts.models import User
from candidates.models import Application
from events.models import EventType
from events.outbox import emit
from interviews.models import Interview, PanelSeat
from jobs.models import Job
from scorecards.models import SCORES, Competency, Scorecard

MAX_COMPETENCIES = 12
REMIND_AFTER = timedelta(hours=24)


class ScorecardError(Exception):
    def __init__(self, code: str, detail: dict | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.detail = detail or {}


def set_competencies(job: Job, items: list[dict]) -> list[Competency]:
    """Replace the job's competencies. Scorecards already written keep theirs."""
    if len(items) > MAX_COMPETENCIES:
        raise ScorecardError("too_many_competencies")
    with transaction.atomic():
        job.competencies.all().delete()
        return Competency.objects.bulk_create(
            [
                Competency(
                    company_id=job.company_id,
                    job=job,
                    name=item["name"].strip(),
                    guidance=item.get("guidance", "").strip(),
                    position=position,
                )
                for position, item in enumerate(items)
            ]
        )


def _blank_ratings(job_id) -> list[dict]:
    return [
        {
            "competency": c.id,
            "name": c.name,
            "guidance": c.guidance,
            "score": None,
            "justification": "",
        }
        for c in Competency.objects.filter(job_id=job_id)
    ]


def scorecard_for(interview: Interview, user: User) -> Scorecard:
    """The person's own scorecard for this interview, started if it wasn't."""
    if not PanelSeat.objects.filter(interview=interview, user=user).exists():
        raise ScorecardError("not_on_panel")
    scorecard, created = Scorecard.objects.get_or_create(
        interview=interview,
        interviewer=user,
        defaults={
            "interviewer_name": user.full_name,
            "ratings": _blank_ratings(interview.application.job_id),
        },
    )
    if not created and scorecard.status == Scorecard.Status.DRAFT:
        # Competencies added since the draft started join it; removed ones stay.
        known = {rating["competency"] for rating in scorecard.ratings}
        extra = [
            r for r in _blank_ratings(interview.application.job_id) if r["competency"] not in known
        ]
        if extra:
            scorecard.ratings = [*scorecard.ratings, *extra]
            scorecard.save(update_fields=["ratings", "updated_at"])
    return scorecard


def _merge(scorecard: Scorecard, data: dict) -> None:
    given = {item["competency"]: item for item in data.get("ratings", [])}
    for rating in scorecard.ratings:
        item = given.get(rating["competency"])
        if item is None:
            continue
        if "score" in item:
            rating["score"] = item["score"]
        if "justification" in item:
            rating["justification"] = item["justification"]
    if "recommendation" in data:
        scorecard.recommendation = data["recommendation"] or ""
    if "summary" in data:
        scorecard.summary = data["summary"]


def save_draft(scorecard: Scorecard, data: dict) -> Scorecard:
    if scorecard.status != Scorecard.Status.DRAFT:
        raise ScorecardError("scorecard_submitted")
    _merge(scorecard, data)
    scorecard.save(update_fields=["ratings", "recommendation", "summary", "updated_at"])
    return scorecard


def _check_complete(scorecard: Scorecard) -> None:
    """Every competency scored, every score backed in writing, and a recommendation."""
    missing = {
        str(rating["competency"]): (
            "score" if rating.get("score") not in SCORES else "justification"
        )
        for rating in scorecard.ratings
        if rating.get("score") not in SCORES or not str(rating.get("justification", "")).strip()
    }
    if missing or not scorecard.recommendation:
        raise ScorecardError(
            "scorecard_incomplete",
            {
                "ratings": missing,
                **({} if scorecard.recommendation else {"recommendation": "missing"}),
            },
        )


def _check_held(interview: Interview) -> None:
    if interview.status != Interview.Status.SCHEDULED or (
        interview.starts_at and interview.starts_at > timezone.now()
    ):
        raise ScorecardError("interview_not_held")


def _snapshot(scorecard: Scorecard) -> dict:
    return {
        "submitted_at": scorecard.submitted_at.isoformat() if scorecard.submitted_at else None,
        "recommendation": scorecard.recommendation,
        "summary": scorecard.summary,
        # A copy: the ratings about to change are these same objects.
        "ratings": copy.deepcopy(scorecard.ratings),
    }


def _emit(kind: str, scorecard: Scorecard, extra: dict | None = None) -> None:
    application = scorecard.interview.application
    emit(
        kind,
        entity_type="application",
        entity_id=application.id,
        label=application.candidate.full_name,
        payload={
            "interview_id": str(scorecard.interview_id),
            "title": scorecard.interview.title,
            # Never what it says: the log is read by people who may still owe theirs.
            "job_id": str(application.job_id),
            **(extra or {}),
        },
    )


def submit(scorecard: Scorecard, data: dict) -> Scorecard:
    """Send it: complete, after the interview, and closed from then on."""
    if scorecard.status != Scorecard.Status.DRAFT:
        raise ScorecardError("scorecard_submitted")
    _check_held(scorecard.interview)
    with transaction.atomic():
        _merge(scorecard, data)
        _check_complete(scorecard)
        scorecard.status = Scorecard.Status.SUBMITTED
        scorecard.submitted_at = timezone.now()
        scorecard.save()
        _emit(EventType.SCORECARD_SUBMITTED, scorecard)
    return scorecard


def correct(scorecard: Scorecard, data: dict, reason: str) -> Scorecard:
    """Change a sent scorecard. The version it replaces stays in its history."""
    if scorecard.status != Scorecard.Status.SUBMITTED:
        raise ScorecardError("scorecard_not_submitted")
    if not reason.strip():
        raise ScorecardError("reason_required")
    with transaction.atomic():
        previous = {
            **_snapshot(scorecard),
            "corrected_at": timezone.now().isoformat(),
            "reason": reason.strip(),
        }
        _merge(scorecard, data)
        _check_complete(scorecard)
        scorecard.history = [*scorecard.history, previous]
        scorecard.submitted_at = timezone.now()
        scorecard.save()
        _emit(EventType.SCORECARD_CORRECTED, scorecard, {"reason": reason.strip()})
    return scorecard


def owed_by(user: User, application: Application) -> bool:
    """Whether this person still owes a scorecard on this candidate: then they read
    no one else's."""
    seats = PanelSeat.objects.filter(
        user=user,
        interview__application=application,
        interview__status=Interview.Status.SCHEDULED,
    ).values_list("interview_id", flat=True)
    sent = Scorecard.objects.filter(
        interviewer=user, interview_id__in=seats, status=Scorecard.Status.SUBMITTED
    ).values_list("interview_id", flat=True)
    return bool(set(seats) - set(sent))


def readable(user: User, application: Application) -> list[Scorecard]:
    """The scorecards this person may read on this candidate: their own, and the
    others' sent ones once they've sent theirs. Never anyone's draft."""
    rows = Scorecard.objects.filter(interview__application=application).select_related("interview")
    if owed_by(user, application):
        rows = rows.filter(interviewer=user)
    else:
        rows = rows.filter(Q(interviewer=user) | Q(status=Scorecard.Status.SUBMITTED))
    return list(rows.order_by("interview__starts_at", "interviewer_name"))


@dataclass
class Progress:
    interview: Interview
    sent: list[str] = field(default_factory=list)
    waiting: list[str] = field(default_factory=list)


def progress(application: Application) -> list[Progress]:
    """Per held interview: who sent their scorecard and who hasn't yet."""
    rows: list[Progress] = []
    held = application.interviews.filter(
        status=Interview.Status.SCHEDULED, starts_at__lte=timezone.now()
    ).order_by("starts_at")
    for interview in held:
        panel = dict(
            User.objects.filter(
                pk__in=interview.seats.values_list("user_id", flat=True)
            ).values_list("pk", "full_name")
        )
        sent = set(
            interview.scorecards.filter(status=Scorecard.Status.SUBMITTED).values_list(
                "interviewer_id", flat=True
            )
        )
        rows.append(
            Progress(
                interview,
                sent=sorted(name for pk, name in panel.items() if pk in sent),
                waiting=sorted(name for pk, name in panel.items() if pk not in sent),
            )
        )
    return rows


def with_counts(applications):
    """Board cards: how many scorecards held interviews expect, and how many came."""
    now = timezone.now()
    expected = (
        PanelSeat.objects.filter(
            interview__application=OuterRef("pk"),
            interview__status=Interview.Status.SCHEDULED,
            interview__starts_at__lte=now,
        )
        .values("interview__application")
        .annotate(total=Count("pk"))
        .values("total")
    )
    sent = (
        Scorecard.objects.filter(
            interview__application=OuterRef("pk"),
            interview__status=Interview.Status.SCHEDULED,
            status=Scorecard.Status.SUBMITTED,
        )
        .values("interview__application")
        .annotate(total=Count("pk"))
        .values("total")
    )
    return applications.annotate(
        scorecards_expected=Coalesce(Subquery(expected), 0),
        scorecards_sent=Coalesce(Subquery(sent), 0),
    )


def counts(application: Application) -> tuple[int, int]:
    expected = getattr(application, "scorecards_expected", None)
    sent = getattr(application, "scorecards_sent", None)
    if expected is None or sent is None:
        row = with_counts(Application.objects.filter(pk=application.pk)).values(
            "scorecards_expected", "scorecards_sent"
        ).first() or {"scorecards_expected": 0, "scorecards_sent": 0}
        expected, sent = row["scorecards_expected"], row["scorecards_sent"]
    return expected, sent


def remind_due(now: datetime | None = None) -> int:
    """A day after an interview, whoever on its panel hasn't sent their scorecard
    gets a notification, once."""
    now = now or timezone.now()
    due = Interview.objects.filter(
        status=Interview.Status.SCHEDULED,
        ends_at__lte=now - REMIND_AFTER,
        scorecards_reminded_at__isnull=True,
    ).select_related("application__candidate", "application__job")
    count = 0
    for interview in due:
        with transaction.atomic():
            claimed = Interview.objects.filter(
                pk=interview.pk, scorecards_reminded_at__isnull=True
            ).update(scorecards_reminded_at=now)
            if not claimed:
                continue
            sent = set(
                interview.scorecards.filter(status=Scorecard.Status.SUBMITTED).values_list(
                    "interviewer_id", flat=True
                )
            )
            owing = [
                str(user)
                for user in interview.seats.values_list("user_id", flat=True)
                if user not in sent
            ]
            if not owing:
                continue
            application = interview.application
            emit(
                EventType.SCORECARD_DUE,
                entity_type="application",
                entity_id=application.id,
                label=application.candidate.full_name,
                payload={
                    "interview_id": str(interview.id),
                    "title": interview.title,
                    "owing": owing,
                    "job_id": str(application.job_id),
                },
                actor=None,
            )
            count += 1
    return count
