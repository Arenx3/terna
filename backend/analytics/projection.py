"""Keeping analytics' tables in step with what happened.

`on_event` is an outbox consumer. Every update is idempotent: a fact only ever
moves forward (the furthest stage, the latest move) or is set from the event
itself, and a stage visit is keyed by the event that started it. Replaying the
audit log through `apply` rebuilds the same tables.
"""

from dataclasses import dataclass
from datetime import datetime

from django.db.models import F, Q
from django.db.models.functions import Greatest

from analytics.models import FUNNEL, ApplicationFact, QuestionAsk, StageVisit
from answers.models import Answer
from candidates.models import Application
from events.models import AuditEvent, EventType
from jobs.models import PipelineStage, Question, StageKind

# The team answering a candidate: moving them on, writing to them, inviting them
# to answer or to an interview. Comments and views are the team talking among
# itself; they leave the candidate waiting.
TEAM_MOVES = frozenset(
    {
        EventType.APPLICATION_STAGE_CHANGED,
        EventType.EMAIL_QUEUED,
        EventType.ANSWERS_INVITED,
        EventType.INTERVIEW_REQUESTED,
    }
)
# An interview on the calendar answers the candidate too, whoever booked it.
INTERVIEW_SET = frozenset({EventType.INTERVIEW_SCHEDULED, EventType.INTERVIEW_RESCHEDULED})
CANDIDATE_MOVES = frozenset({EventType.APPLICATION_SUBMITTED, EventType.ANSWERS_SUBMITTED})
STAGE_MOVES = frozenset({EventType.APPLICATION_STAGE_CHANGED, EventType.APPLICATION_WITHDRAWN})
FUNNEL_INDEX = {kind: index for index, kind in enumerate(FUNNEL)}


@dataclass
class Happened:
    """What a projection needs of an event, from the outbox or the audit log."""

    id: int
    type: str
    entity_id: str
    actor_id: object
    payload: dict
    occurred_at: datetime


def on_event(event) -> None:
    apply(
        Happened(
            id=event.id,
            type=event.type,
            entity_id=event.entity_id,
            actor_id=event.actor_id,
            payload=event.payload or {},
            occurred_at=event.occurred_at,
        )
    )


class NotYet(Exception):  # noqa: N818 (a state, not an error)
    """An event about an application whose own `submitted` hasn't been projected yet:
    two dispatchers can deliver one company's events in parallel batches. Raising
    leaves the event pending, so the next run delivers it, in order this time."""


def _waiting_for_submission(event: Happened) -> bool:
    pk = _application_id(event)
    if pk is None or ApplicationFact.objects.filter(pk=pk).exists():
        return False
    # Gone (purged, deleted): nothing will ever come, so there's nothing to wait for.
    return Application.objects.filter(pk=pk).exists()


def apply(event: Happened) -> None:
    if event.type != EventType.APPLICATION_SUBMITTED and _waiting_for_submission(event):
        relevant = (
            event.type in STAGE_MOVES
            or event.type in CANDIDATE_MOVES
            or event.type in INTERVIEW_SET
            or (event.type in TEAM_MOVES and event.actor_id is not None)
        )
        if relevant:
            raise NotYet(event.id)
    if event.type == EventType.APPLICATION_SUBMITTED:
        _submitted(event)
    elif event.type in STAGE_MOVES:
        _moved(event)
    elif event.type == EventType.ANSWERS_INVITED:
        _asked(event)
    elif event.type == EventType.ANSWERS_SUBMITTED:
        _answered(event)
    if (event.type in TEAM_MOVES and event.actor_id is not None) or event.type in INTERVIEW_SET:
        _touch(event, "last_team_at")
    elif event.type in CANDIDATE_MOVES:
        _touch(event, "last_candidate_at")


def _application_id(event: Happened) -> int | None:
    try:
        return int(event.entity_id)
    except (TypeError, ValueError):
        return None


def _touch(event: Happened, field: str) -> None:
    pk = _application_id(event)
    if pk is None:
        return
    ApplicationFact.objects.filter(pk=pk).filter(
        Q(**{f"{field}__isnull": True}) | Q(**{f"{field}__lt": event.occurred_at})
    ).update(**{field: event.occurred_at})


def _submitted(event: Happened) -> None:
    application = Application.objects.filter(pk=_application_id(event)).first()
    if application is None:
        return  # deleted since: nothing to count
    stage = event.payload.get("stage") or {}
    first = PipelineStage.objects.filter(job_id=application.job_id).order_by("position").first()
    ApplicationFact.objects.get_or_create(
        application=application,
        defaults={
            "job_id": application.job_id,
            "source": event.payload.get("source") or application.source,
            "submitted_at": event.occurred_at,
        },
    )
    StageVisit.objects.get_or_create(
        source_event_id=event.id,
        defaults={
            "application": application,
            "job_id": application.job_id,
            "kind": stage.get("kind") or (first.kind if first else StageKind.APPLIED),
            "entered_at": event.occurred_at,
        },
    )


def _moved(event: Happened) -> None:
    pk = _application_id(event)
    target = event.payload.get("to") or {}
    kind = target.get("kind")
    fact = ApplicationFact.objects.filter(pk=pk).first()
    if fact is None or kind is None:
        return
    # The visit before this move ends here; this move's own visit is left alone,
    # so delivering the event twice changes nothing.
    StageVisit.objects.filter(
        application_id=pk, left_at__isnull=True, entered_at__lte=event.occurred_at
    ).exclude(source_event_id=event.id).update(left_at=event.occurred_at)
    StageVisit.objects.get_or_create(
        source_event_id=event.id,
        defaults={
            "application_id": pk,
            "job_id": fact.job_id,
            "kind": kind,
            "entered_at": event.occurred_at,
        },
    )

    changes: dict = {}
    if kind in FUNNEL_INDEX:
        changes["furthest"] = Greatest(F("furthest"), FUNNEL_INDEX[kind])
    # Each outcome holds from the move into it; moving out again undoes it.
    withdrawn = event.type == EventType.APPLICATION_WITHDRAWN
    changes["hired_at"] = event.occurred_at if kind == StageKind.HIRED else None
    changes["rejected_at"] = event.occurred_at if kind == StageKind.REJECTED else None
    changes["withdrawn_at"] = event.occurred_at if withdrawn else None
    # Only the latest move decides the outcome, even if an older one arrives late.
    ApplicationFact.objects.filter(pk=pk, last_move_id__lt=event.id).update(
        last_move_id=event.id, **changes
    )


def _asked(event: Happened) -> None:
    application = Application.objects.filter(pk=_application_id(event)).first()
    if application is None:
        return
    questions = Question.objects.filter(job_id=application.job_id)
    # Asked again: the first time counts, and what was already answered stays.
    QuestionAsk.objects.bulk_create(
        [
            QuestionAsk(
                company_id=application.company_id,
                application=application,
                job_id=application.job_id,
                question_id=question.id,
                formats=list(question.formats),
                asked_at=event.occurred_at,
            )
            for question in questions
        ],
        ignore_conflicts=True,
    )


def _answered(event: Happened) -> None:
    pk = _application_id(event)
    answers = Answer.objects.filter(request__application_id=pk, question_id__isnull=False)
    for question_id, answer_format in answers.values_list("question_id", "format"):
        QuestionAsk.objects.filter(application_id=pk, question_id=question_id).update(
            answered_at=event.occurred_at, answered_format=answer_format
        )


RELEVANT = sorted(
    {EventType.APPLICATION_SUBMITTED, EventType.ANSWERS_INVITED, EventType.ANSWERS_SUBMITTED}
    | STAGE_MOVES
    | TEAM_MOVES
    | INTERVIEW_SET
)


def rebuild() -> int:
    """Throw this company's tables away and replay its audit log, oldest first.
    Purged applications keep their anonymous records: their events no longer carry
    what a replay needs, and their figures must not change."""
    purged = set(
        ApplicationFact.objects.filter(purged_at__isnull=False).values_list("pk", flat=True)
    )
    ApplicationFact.objects.filter(purged_at__isnull=True).delete()
    StageVisit.objects.exclude(application_id__in=purged).delete()
    QuestionAsk.objects.exclude(application_id__in=purged).delete()
    count = 0
    events = AuditEvent.objects.filter(entity_type="application", type__in=RELEVANT).order_by(
        "source_event_id"
    )
    for row in events.iterator():
        if _application_id(row) in purged:
            continue
        apply(
            Happened(
                id=row.source_event_id,
                type=row.type,
                entity_id=row.entity_id,
                actor_id=row.actor_id,
                payload=row.payload or {},
                occurred_at=row.occurred_at,
            )
        )
        count += 1
    return count
