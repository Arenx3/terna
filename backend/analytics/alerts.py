"""Candidates waiting on the team: they moved last (applied, sent their answers)
and nobody on the team has answered them since, for longer than the company
allows. Admins and recruiters are told once per wait, through the notifications.
"""

from datetime import datetime, timedelta

from django.db import transaction
from django.db.models import F, Q, QuerySet
from django.utils import timezone

from accounts.models import Membership
from analytics.models import ApplicationFact
from events.models import EventType
from events.outbox import emit
from tenancy.models import Company

MANAGERS = (Membership.Role.ADMIN, Membership.Role.RECRUITER)


def alert_days() -> int:
    """How many days a candidate may wait before the team hears about it; 0 is off."""
    return Company.objects.values_list("response_alert_days", flat=True).get()


def waiting(days: int, now: datetime | None = None) -> QuerySet[ApplicationFact]:
    """Still in the process, waiting on the team for longer than `days`."""
    now = now or timezone.now()
    return (
        ApplicationFact.objects.filter(
            hired_at__isnull=True,
            rejected_at__isnull=True,
            last_candidate_at__lt=now - timedelta(days=days),
        )
        .filter(Q(last_team_at__isnull=True) | Q(last_team_at__lt=F("last_candidate_at")))
        .order_by("last_candidate_at")
    )


def alert(now: datetime | None = None) -> int:
    """Tell the team about each candidate who started waiting too long ago, once."""
    now = now or timezone.now()
    days = alert_days()
    if not days:
        return 0
    recipients = [
        str(pk)
        for pk in Membership.objects.filter(role__in=MANAGERS).values_list("user_id", flat=True)
    ]
    due = (
        waiting(days, now)
        .filter(Q(alerted_at__isnull=True) | Q(alerted_at__lt=F("last_candidate_at")))
        .select_related("application__candidate", "job")
    )
    count = 0
    for fact in due:
        with transaction.atomic():
            claimed = (
                ApplicationFact.objects.filter(pk=fact.pk)
                .filter(Q(alerted_at__isnull=True) | Q(alerted_at__lt=F("last_candidate_at")))
                .update(alerted_at=now)
            )
            if not claimed or not recipients:
                continue
            emit(
                EventType.APPLICATION_AWAITING,
                entity_type="application",
                entity_id=fact.pk,
                label=fact.application.candidate.full_name,
                payload={
                    "job_id": str(fact.job_id),
                    "job_title": fact.job.title,
                    "since": fact.last_candidate_at,
                    "days": days,
                    "notify": recipients,
                },
                actor=None,
            )
            count += 1
    return count
