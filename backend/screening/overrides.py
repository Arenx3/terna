"""People correcting Terna: a verdict decided by a recruiter, with the reason why.

Terna suggests and the person decides. A correction replaces the suggestion in
the candidate's summary and on the board, keeps the suggestion beside it, and
goes to the audit log. It applies while the requirement keeps its text.
"""

from collections import Counter

from django.utils import timezone

from candidates.models import Application
from events.models import EventType
from events.outbox import emit
from jobs.models import Requirement
from screening.models import RequirementMatch, Screening, Verdict, VerdictOverride


class NotScreenedError(Exception):
    """There is no suggestion to correct yet: the screening hasn't finished."""


def active(application_id, requirements: list[Requirement]) -> dict[int, VerdictOverride]:
    """The corrections that still apply, by requirement id: their text hasn't changed."""
    texts = {r.id: r.text for r in requirements}
    return {
        row.requirement_id: row
        for row in VerdictOverride.objects.filter(
            application_id=application_id, requirement_id__in=texts
        )
        if texts[row.requirement_id] == row.requirement_text
    }


def recount(screening: Screening) -> None:
    """Set the screening's counts from the decided verdicts: a person's where there is
    one, Terna's otherwise. The caller saves."""
    requirements = list(Requirement.objects.filter(job_id=screening.application.job_id))
    suggested = dict(
        RequirementMatch.objects.filter(screening=screening).values_list(
            "requirement_id", "verdict"
        )
    )
    decided = active(screening.application_id, requirements)
    counts: Counter = Counter()
    for requirement in requirements:
        override = decided.get(requirement.id)
        verdict = override.verdict if override else suggested.get(requirement.id)
        counts[(requirement.kind, "total")] += 1
        counts[(requirement.kind, verdict)] += 1
    screening.must_total = counts[("must", "total")]
    screening.must_meets = counts[("must", Verdict.MEETS)]
    screening.must_partial = counts[("must", Verdict.PARTIAL)]
    screening.nice_total = counts[("nice", "total")]
    screening.nice_meets = counts[("nice", Verdict.MEETS)]
    screening.nice_partial = counts[("nice", Verdict.PARTIAL)]


def _ready_screening(application: Application) -> Screening:
    screening = (
        Screening.objects.select_for_update()
        .select_related("application")
        .filter(application=application, status=Screening.Status.READY)
        .first()
    )
    if screening is None:
        raise NotScreenedError
    return screening


def _emit(type: EventType, application: Application, screening: Screening, payload: dict):
    emit(
        type,
        entity_type="application",
        entity_id=application.id,
        label=application.candidate.full_name,
        payload={
            "job_id": str(application.job_id),
            "must": [screening.must_meets, screening.must_total],
            "nice": [screening.nice_meets, screening.nice_total],
            **payload,
        },
    )


def decide(
    application: Application, requirement: Requirement, verdict: str, reason: str, by
) -> VerdictOverride:
    """Record a person's verdict on a requirement. Deciding again replaces it."""
    screening = _ready_screening(application)
    match = RequirementMatch.objects.filter(screening=screening, requirement=requirement).first()
    suggested = match.verdict if match else ""
    override, _ = VerdictOverride.objects.update_or_create(
        application=application,
        requirement=requirement,
        defaults={
            "requirement_text": requirement.text,
            "verdict": verdict,
            "suggested": suggested,
            "reason": reason,
            "decided_by": by,
            "decided_by_name": by.full_name,
            "decided_at": timezone.now(),
        },
    )
    recount(screening)
    screening.save()
    _emit(
        EventType.SCREENING_OVERRIDDEN,
        application,
        screening,
        {
            "requirement": requirement.text,
            "suggested": suggested,
            "verdict": verdict,
            "reason": reason,
        },
    )
    return override


def withdraw(application: Application, requirement: Requirement) -> bool:
    """Go back to Terna's suggestion. False if there was no correction to withdraw."""
    screening = _ready_screening(application)
    deleted, _ = VerdictOverride.objects.filter(
        application=application, requirement=requirement
    ).delete()
    if not deleted:
        return False
    recount(screening)
    screening.save()
    _emit(
        EventType.SCREENING_OVERRIDE_WITHDRAWN,
        application,
        screening,
        {"requirement": requirement.text},
    )
    return True
