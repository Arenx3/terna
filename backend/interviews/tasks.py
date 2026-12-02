from celery import shared_task
from django.core.mail import EmailMultiAlternatives

from accounts.models import User
from events.models import EventType, OutboxEvent
from interviews import services, text
from interviews.models import Interview, Schedule
from tenancy.context import all_company_ids, tenant_context
from tenancy.tasks import tenant_task

SUBJECTS = {
    "es": {
        EventType.INTERVIEW_SCHEDULED: "Entrevista agendada: {title}",
        EventType.INTERVIEW_RESCHEDULED: "Entrevista con nuevo horario: {title}",
        EventType.INTERVIEW_CANCELLED: "Entrevista cancelada: {title}",
    },
    "en": {
        EventType.INTERVIEW_SCHEDULED: "Interview scheduled: {title}",
        EventType.INTERVIEW_RESCHEDULED: "Interview moved: {title}",
        EventType.INTERVIEW_CANCELLED: "Interview cancelled: {title}",
    },
}


@tenant_task()
def send_panel_invitations(company_id: str, event_id: int) -> int:
    """The calendar invitation (or its cancellation) to each interviewer, in their
    language. Safe to repeat: calendars apply the same UID and SEQUENCE once."""
    event = OutboxEvent.objects.filter(id=event_id).first()
    if event is None:
        return 0
    interview = (
        Interview.objects.select_related("application__candidate", "application__job")
        .filter(pk=event.payload.get("interview_id"))
        .first()
    )
    if interview is None or interview.starts_at is None:
        return 0
    cancel = event.type == EventType.INTERVIEW_CANCELLED
    people = User.objects.filter(pk__in=interview.seats.values_list("user_id", flat=True))
    zones = dict(Schedule.objects.filter(user__in=people).values_list("user_id", "timezone"))
    sent = 0
    for person in people:
        language = person.language if person.language in SUBJECTS else "es"
        title = f"{interview.title} · {interview.application.candidate.full_name}"
        subject = SUBJECTS[language][event.type].format(title=title)
        body = "\n".join(
            [
                interview.application.job.title,
                text.when(interview.starts_at, zones.get(person.id, "UTC"), language),
                text.where(interview, language),
            ]
        )
        ics = services.panel_invitation(interview, language, cancel=cancel)
        method = "CANCEL" if cancel else "REQUEST"
        message = EmailMultiAlternatives(subject, body, None, [person.email])
        message.attach_alternative(ics, f"text/calendar; method={method}; charset=UTF-8")
        message.attach("invite.ics", ics, "application/ics")
        message.send()
        sent += 1
    return sent


@shared_task(ignore_result=True)
def remind_interviews() -> int:
    """Every few minutes: tomorrow's interviews remind their candidates, once."""
    total = 0
    for company_id in all_company_ids():
        with tenant_context(company_id):
            total += services.remind_due()
    return total
