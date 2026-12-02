"""Interviews: the team asks, the candidate picks a time, every calendar hears it.

Asking creates the interview with its panel and emails the candidate a link to their
portal. Picking a time holds it on every interviewer's calendar at once; the database
refuses a hold that overlaps another, so two candidates can't take the same time.
Each change goes out as a calendar invitation (the same event, updated or
cancelled), to the candidate through their email history and to the panel directly.
"""

from datetime import datetime, timedelta
from types import SimpleNamespace

from django.db import IntegrityError, transaction
from django.utils import timezone

from accounts.models import Membership, User
from candidates import collaboration
from candidates.models import Application
from events.models import EventType, OutboxEvent
from events.outbox import current_actor, emit
from interviews import calendar, slots, text
from interviews.models import Interview, PanelSeat
from jobs.models import StageKind

MIN_MINUTES, MAX_MINUTES = 15, 240
MAX_PANEL = 6
MAX_WINDOW = timedelta(days=60)
REMIND_BEFORE = timedelta(hours=24)


class InterviewError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _candidate_actor(application: Application) -> SimpleNamespace:
    # Candidates have no account: the event names them, without a user id.
    return SimpleNamespace(id=None, full_name=application.candidate.full_name)


def values(interview: Interview, language: str) -> dict[str, str]:
    """What an interview email may say about it."""
    values = {"interview.title": interview.title}
    if interview.starts_at:
        values["interview.when"] = text.when(
            interview.starts_at, interview.candidate_timezone, language
        )
        values["interview.where"] = text.where(interview, language)
    return values


def create(
    application: Application,
    *,
    title: str,
    duration_minutes: int,
    mode: str,
    location: str,
    panel: list,
    window_starts_at: datetime,
    window_ends_at: datetime,
) -> Interview:
    """Ask the candidate to pick a time for an interview with this panel."""
    from messaging import sending
    from messaging.models import TemplateKind

    if application.stage.kind in (StageKind.HIRED, StageKind.REJECTED):
        raise InterviewError("application_finished")
    if not MIN_MINUTES <= duration_minutes <= MAX_MINUTES:
        raise InterviewError("interview_duration")
    if (
        window_ends_at <= window_starts_at
        or window_ends_at - window_starts_at > MAX_WINDOW
        or window_ends_at <= timezone.now()
    ):
        raise InterviewError("interview_window")
    members = {
        membership.user_id: membership
        for membership in Membership.objects.filter(user_id__in=panel).select_related("user")
    }
    if not panel or len(set(panel)) > MAX_PANEL or len(members) != len(set(panel)):
        raise InterviewError("interview_panel")

    actor = current_actor()
    with transaction.atomic():
        interview = Interview.objects.create(
            application=application,
            title=title,
            duration_minutes=duration_minutes,
            mode=mode,
            location=location,
            window_starts_at=window_starts_at,
            window_ends_at=window_ends_at,
            created_by=actor if isinstance(actor, User) else None,
            created_by_name=getattr(actor, "full_name", ""),
        )
        PanelSeat.objects.bulk_create(
            [
                PanelSeat(company_id=application.company_id, interview=interview, user_id=user)
                for user in members
            ]
        )
        # Interviewers see only the candidates they're assigned to: the panel is.
        interviewers = {
            user
            for user, membership in members.items()
            if membership.role == Membership.Role.INTERVIEWER
        }
        assigned = set(application.assignments.values_list("user_id", flat=True))
        if interviewers - assigned:
            collaboration.assign_interviewers(application, list(assigned | interviewers))
        sending.queue_from_template(
            application,
            TemplateKind.INTERVIEW_INVITATION,
            extra=values(interview, sending.language_of(application)),
            actor=actor,
        )
        emit(
            EventType.INTERVIEW_REQUESTED,
            entity_type="application",
            entity_id=application.id,
            label=application.candidate.full_name,
            payload={
                "interview_id": str(interview.id),
                "title": title,
                "job_id": str(application.job_id),
                "panel": sorted(m.user.full_name for m in members.values()),
            },
        )
    return interview


def book(interview: Interview, starts_at: datetime, candidate_timezone: str) -> Interview:
    """The candidate takes a time, or changes it. Every interviewer's calendar holds it
    at once, or none does."""
    from messaging import sending
    from messaging.models import TemplateKind

    application = interview.application
    if interview.status == Interview.Status.CANCELLED:
        raise InterviewError("interview_cancelled")
    if application.stage.kind in (StageKind.HIRED, StageKind.REJECTED):
        raise InterviewError("application_finished")
    if starts_at not in slots.free_starts(interview):
        raise InterviewError("slot_taken")

    rescheduling = interview.status == Interview.Status.SCHEDULED
    ends_at = starts_at + timedelta(minutes=interview.duration_minutes)
    try:
        with transaction.atomic():
            locked = Interview.objects.select_for_update().get(pk=interview.pk)
            if locked.status == Interview.Status.CANCELLED:
                raise InterviewError("interview_cancelled")
            # The database refuses a hold overlapping another of the same person.
            PanelSeat.objects.filter(interview=locked).update(starts_at=starts_at, ends_at=ends_at)
            locked.starts_at, locked.ends_at = starts_at, ends_at
            locked.status = Interview.Status.SCHEDULED
            locked.candidate_timezone = candidate_timezone[:64]
            locked.reminded_at = None
            if rescheduling:
                locked.sequence += 1
            locked.save()
            language = sending.language_of(application)
            sending.queue_from_template(
                application,
                TemplateKind.INTERVIEW_SCHEDULED,
                extra=values(locked, language),
                actor=_candidate_actor(application),
                calendar=candidate_invitation(locked, language),
            )
            emit(
                EventType.INTERVIEW_RESCHEDULED if rescheduling else EventType.INTERVIEW_SCHEDULED,
                entity_type="application",
                entity_id=application.id,
                label=application.candidate.full_name,
                payload={
                    "interview_id": str(locked.id),
                    "title": locked.title,
                    "starts_at": starts_at,
                    "job_id": str(application.job_id),
                },
                actor=_candidate_actor(application),
            )
    except IntegrityError as exc:
        raise InterviewError("slot_taken") from exc
    return locked


def cancel(interview: Interview) -> Interview:
    """Call the interview off: the time is freed, and whoever had it in their calendar
    gets the cancellation."""
    from messaging import sending
    from messaging.models import TemplateKind

    if interview.status == Interview.Status.CANCELLED:
        return interview
    application = interview.application
    was_scheduled = interview.status == Interview.Status.SCHEDULED
    with transaction.atomic():
        interview.status = Interview.Status.CANCELLED
        interview.sequence += 1
        interview.save(update_fields=["status", "sequence", "updated_at"])
        if was_scheduled:
            language = sending.language_of(application)
            sending.queue_from_template(
                application,
                TemplateKind.INTERVIEW_CANCELLED,
                extra=values(interview, language),
                actor=current_actor(),
                calendar=candidate_invitation(interview, language, cancel=True),
            )
        # Freed after the email is written: the cancellation still says which time.
        PanelSeat.objects.filter(interview=interview).update(starts_at=None, ends_at=None)
        emit(
            EventType.INTERVIEW_CANCELLED,
            entity_type="application",
            entity_id=application.id,
            label=application.candidate.full_name,
            payload={
                "interview_id": str(interview.id),
                "title": interview.title,
                "was_scheduled": was_scheduled,
                "starts_at": interview.starts_at,
                "job_id": str(application.job_id),
            },
        )
    return interview


def _summary(interview: Interview) -> str:
    return f"{interview.title} · {interview.application.job.title}"


def _company_name() -> str:
    from tenancy.models import Company

    return Company.objects.values_list("name", flat=True).get()


def _panel(interview: Interview) -> list[calendar.Attendee]:
    people = User.objects.filter(pk__in=interview.seats.values_list("user_id", flat=True)).order_by(
        "full_name"
    )
    return [calendar.Attendee(person.full_name, person.email) for person in people]


def candidate_invitation(interview: Interview, language: str, *, cancel: bool = False) -> str:
    candidate = interview.application.candidate
    description = text.where(interview, language)
    return calendar.invitation(
        interview,
        summary=_summary(interview),
        description=description,
        organizer_name=_company_name(),
        attendees=[calendar.Attendee(candidate.full_name, candidate.email)],
        cancel=cancel,
    )


def panel_invitation(interview: Interview, language: str, *, cancel: bool = False) -> str:
    candidate = interview.application.candidate
    description = f"{candidate.full_name}\n{text.where(interview, language)}"
    return calendar.invitation(
        interview,
        summary=f"{_summary(interview)} · {candidate.full_name}",
        description=description,
        organizer_name=_company_name(),
        attendees=_panel(interview),
        cancel=cancel,
    )


def on_event(event: OutboxEvent) -> None:
    """Outbox consumer: the panel's calendars follow the interview."""
    if event.type not in (
        EventType.INTERVIEW_SCHEDULED,
        EventType.INTERVIEW_RESCHEDULED,
        EventType.INTERVIEW_CANCELLED,
    ):
        return
    if event.type == EventType.INTERVIEW_CANCELLED and not event.payload.get("was_scheduled"):
        return
    from interviews.tasks import send_panel_invitations

    company_id, event_id = str(event.company_id), event.id
    transaction.on_commit(lambda: send_panel_invitations.delay(company_id, event_id))


def remind_due(now: datetime | None = None) -> int:
    """Interviews starting within a day whose candidate hasn't been reminded."""
    from messaging import sending
    from messaging.models import TemplateKind

    now = now or timezone.now()
    due = Interview.objects.filter(
        status=Interview.Status.SCHEDULED,
        reminded_at__isnull=True,
        starts_at__gt=now,
        starts_at__lte=now + REMIND_BEFORE,
    ).select_related("application__candidate", "application__job", "application__stage")
    count = 0
    for interview in due:
        with transaction.atomic():
            claimed = Interview.objects.filter(pk=interview.pk, reminded_at__isnull=True).update(
                reminded_at=now
            )
            if not claimed:
                continue
            application = interview.application
            sending.queue_from_template(
                application,
                TemplateKind.INTERVIEW_REMINDER,
                extra=values(interview, sending.language_of(application)),
            )
            count += 1
    return count
