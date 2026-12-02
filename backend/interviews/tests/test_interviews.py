"""Interviews: the panel's hours, the candidate picking a time, and every calendar
following along."""

import re
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from django.core import mail
from django.utils import timezone
from rest_framework.test import APIClient

from candidates.tests.conftest import PDF, Visitor
from events.models import OutboxEvent
from interviews import calendar, services, slots
from interviews.models import Interview, PanelSeat
from messaging.models import EmailMessage
from tenancy.context import tenant_context

pytestmark = pytest.mark.django_db

# 09:00–12:00 in Mexico City (UTC-6) and 16:00–20:00 UTC meet at 16:00–18:00 UTC.
MEXICO_MORNINGS = {
    "timezone": "America/Mexico_City",
    "weekly": [{"weekday": day, "start": "09:00", "end": "12:00"} for day in range(7)],
}
UTC_EVENINGS = {
    "timezone": "UTC",
    "weekly": [{"weekday": day, "start": "16:00", "end": "20:00"} for day in range(7)],
}


def portal_token(email: str) -> str:
    [message] = [m for m in mail.outbox if m.to == [email] and "/portal/" in m.body][-1:]
    return re.search(r"/portal/(\S+)", message.body).group(1)


@pytest.fixture
def applied(acme, open_job, instant, deliver):
    """Lucía and Mario applied; returns {name: (application, portal token)}."""
    found = {}
    for name, email in (("Lucía Torres", "lucia@example.com"), ("Mario Ruiz", "mario@example.com")):
        visitor = Visitor(acme, open_job)
        spanish = {"HTTP_ACCEPT_LANGUAGE": "es"}
        response = visitor.apply(visitor.upload(PDF), spanish, full_name=name, email=email)
        assert response.status_code == 202
    deliver()
    rows = acme.client("recruiter").get(f"/api/jobs/{open_job['id']}/applications/").json()
    for row in rows:
        email = (
            "lucia@example.com"
            if row["candidate"]["full_name"].startswith("Luc")
            else ("mario@example.com")
        )
        found[row["candidate"]["full_name"].split()[0]] = (row, portal_token(email))
    return found


@pytest.fixture
def hours(acme):
    assert (
        acme.client("interviewer")
        .put("/api/me/schedule/", MEXICO_MORNINGS, format="json")
        .status_code
        == 200
    )
    assert (
        acme.client("recruiter").put("/api/me/schedule/", UTC_EVENINGS, format="json").status_code
        == 200
    )


def ask(acme, application, **overrides):
    start = timezone.now() + timedelta(days=1)
    payload = {
        "title": "Entrevista técnica",
        "duration_minutes": 60,
        "mode": "video",
        "location": "https://meet.example/abc-defg",
        "panel": [str(acme.people["interviewer"].id), str(acme.people["recruiter"].id)],
        "window_starts_at": start.isoformat(),
        "window_ends_at": (start + timedelta(days=7)).isoformat(),
        **overrides,
    }
    return acme.client("recruiter").post(
        f"/api/applications/{application['id']}/interviews/", payload, format="json"
    )


def free(token: str, interview_id: str) -> list[str]:
    response = APIClient().get(f"/api/portal/{token}/interviews/{interview_id}/slots/")
    assert response.status_code == 200, response.json()
    return response.json()["starts"]


def book(token: str, interview_id: str, starts_at: str, zone: str = "America/Bogota"):
    return APIClient().post(
        f"/api/portal/{token}/interviews/{interview_id}/book/",
        {"starts_at": starts_at, "timezone": zone},
        format="json",
    )


def calendars_sent() -> list[str]:
    return [
        content
        for message in mail.outbox
        for content, mimetype in getattr(message, "alternatives", [])
        if mimetype.startswith("text/calendar")
    ]


def test_the_candidate_sees_only_when_the_whole_panel_is_free(acme, applied, hours, deliver):
    application, token = applied["Lucía"]
    interview = ask(acme, application).json()
    assert interview["status"] == "awaiting"
    assert {p["full_name"] for p in interview["panel"]} == {"Interviewer Acme", "Recruiter Acme"}

    starts = [datetime.fromisoformat(s) for s in free(token, interview["id"])]
    assert starts
    assert {(s.astimezone(UTC).hour, s.minute) for s in starts} == {(16, 0), (16, 30), (17, 0)}

    # A day off takes that day away.
    first = starts[0].astimezone(UTC)
    day = first.replace(hour=0, minute=0)
    acme.client("interviewer").post(
        "/api/me/time-off/",
        {"starts_at": day.isoformat(), "ends_at": (day + timedelta(days=1)).isoformat()},
        format="json",
    )
    later = [datetime.fromisoformat(s) for s in free(token, interview["id"])]
    assert all(s.astimezone(UTC).date() != first.date() for s in later)

    # The team sees the same, and who hasn't set hours.
    preview = acme.client("recruiter").get(f"/api/interviews/{interview['id']}/slots/").json()
    assert preview["without_hours"] == []
    assert len(preview["starts"]) == len(later)


def test_asking_emails_the_candidate_and_brings_interviewers_in(acme, applied, hours, deliver):
    application, token = applied["Lucía"]
    mail.outbox.clear()
    ask(acme, application)
    deliver()

    [invitation] = [m for m in mail.outbox if m.to == ["lucia@example.com"]]
    assert invitation.subject.startswith("Elige el horario de tu entrevista")
    assert "/portal/" in invitation.body
    # The interviewer on the panel can now open the candidate.
    assert (
        acme.client("interviewer").get(f"/api/applications/{application['id']}/").status_code == 200
    )
    [shown] = APIClient().get(f"/api/portal/{token}/").json()["applications"][0]["interviews"]
    assert (shown["status"], shown["location"]) == ("awaiting", "")


def test_booking_holds_every_calendar_and_sends_the_invitations(acme, applied, hours, deliver):
    application, token = applied["Lucía"]
    interview = ask(acme, application).json()
    deliver()
    mail.outbox.clear()
    starts_at = free(token, interview["id"])[0]

    response = book(token, interview["id"], starts_at)

    assert response.status_code == 200, response.json()
    [shown] = response.json()["applications"][0]["interviews"]
    assert shown["status"] == "scheduled"
    assert shown["location"] == "https://meet.example/abc-defg"
    with tenant_context(acme.company.id):
        seats = list(PanelSeat.objects.filter(interview_id=interview["id"]))
        assert {seat.starts_at.isoformat() for seat in seats} == {
            datetime.fromisoformat(starts_at).isoformat()
        }
        event = OutboxEvent.objects.get(type="interview.scheduled")
        assert (event.actor_id, event.actor_name) == (None, "Lucía Torres")

    deliver()
    [confirmation] = [m for m in mail.outbox if m.to == ["lucia@example.com"]]
    assert confirmation.subject == "Entrevista confirmada: Senior Backend Engineer"
    assert "(America/Bogota)" in confirmation.body
    invitations = calendars_sent()
    assert len(invitations) == 3  # the candidate and both interviewers
    stamp = datetime.fromisoformat(starts_at).astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
    for ics in invitations:
        assert "METHOD:REQUEST" in ics
        assert f"UID:{interview['id']}@terna" in ics
        assert f"DTSTART:{stamp}" in ics
        assert "SEQUENCE:0" in ics
    ics = APIClient().get(f"/api/portal/{token}/interviews/{interview['id']}/calendar/")
    assert ics["Content-Type"].startswith("text/calendar")


def test_two_candidates_cant_take_the_same_time(acme, applied, hours, deliver, monkeypatch):
    lucia, lucia_token = applied["Lucía"]
    mario, mario_token = applied["Mario"]
    first = ask(acme, lucia).json()
    second = ask(acme, mario, panel=[str(acme.people["interviewer"].id)]).json()
    taken = free(lucia_token, first["id"])[0]
    assert taken in free(mario_token, second["id"])

    assert book(lucia_token, first["id"], taken).status_code == 200

    # Gone from the list, and refused if asked for anyway.
    assert taken not in free(mario_token, second["id"])
    refused = book(mario_token, second["id"], taken)
    assert refused.status_code == 409
    assert refused.json()["code"] == "slot_taken"

    # Both looked at the same list at the same moment: the database still says no.
    monkeypatch.setattr(
        slots, "free_starts", lambda interview, now=None: [datetime.fromisoformat(taken)]
    )
    raced = book(mario_token, second["id"], taken)
    assert raced.status_code == 409
    assert raced.json()["code"] == "slot_taken"
    with tenant_context(acme.company.id):
        assert Interview.objects.get(pk=second["id"]).status == "awaiting"


def test_a_new_time_or_a_cancellation_updates_the_same_event(acme, applied, hours, deliver):
    application, token = applied["Lucía"]
    interview = ask(acme, application).json()
    first, second = free(token, interview["id"])[:2]
    book(token, interview["id"], first)
    deliver()
    mail.outbox.clear()

    assert book(token, interview["id"], second).status_code == 200
    deliver()
    moved = calendars_sent()
    assert moved
    assert all("SEQUENCE:1" in ics for ics in moved)
    assert all(f"UID:{interview['id']}@terna" in ics for ics in moved)
    mail.outbox.clear()

    cancelled = acme.client("recruiter").post(f"/api/interviews/{interview['id']}/cancel/")
    assert cancelled.json()["status"] == "cancelled"
    deliver()
    gone = calendars_sent()
    assert len(gone) == 3
    assert all("METHOD:CANCEL" in ics and "STATUS:CANCELLED" in ics for ics in gone)
    assert all("SEQUENCE:2" in ics for ics in gone)
    with tenant_context(acme.company.id):
        assert not PanelSeat.objects.filter(starts_at__isnull=False).exists()
    # Off the portal, and nothing left to book.
    assert APIClient().get(f"/api/portal/{token}/").json()["applications"][0]["interviews"] == []
    assert book(token, interview["id"], second).status_code == 404


def test_a_reminder_goes_once_the_day_before(acme, applied, hours, deliver):
    application, token = applied["Lucía"]
    interview = ask(acme, application).json()
    starts_at = datetime.fromisoformat(free(token, interview["id"])[0])
    book(token, interview["id"], starts_at.isoformat())

    with tenant_context(acme.company.id):
        assert services.remind_due(now=starts_at - timedelta(hours=30)) == 0
        assert services.remind_due(now=starts_at - timedelta(hours=20)) == 1
        assert services.remind_due(now=starts_at - timedelta(hours=10)) == 0
        [reminder] = EmailMessage.objects.filter(kind="interview_reminder")
    assert reminder.subject == "Recordatorio: tu entrevista para Senior Backend Engineer"


def test_who_can_ask_and_who_can_see(acme, globex, applied, hours):
    application, token = applied["Lucía"]
    refused = acme.client("interviewer").post(
        f"/api/applications/{application['id']}/interviews/", {}, format="json"
    )
    assert refused.status_code == 403
    outsider = ask(acme, application, panel=[str(globex.people["recruiter"].id)])
    assert outsider.status_code == 409
    assert outsider.json()["code"] == "interview_panel"
    short = ask(acme, application, duration_minutes=5)
    assert short.status_code == 400

    interview = ask(acme, application).json()
    assert (
        globex.client("admin").get(f"/api/interviews/{interview['id']}/slots/").status_code == 404
    )
    assert (
        APIClient().get(f"/api/portal/{token}/interviews/{uuid.uuid4()}/slots/").status_code == 404
    )


def test_hours_are_checked(acme):
    client = acme.client("interviewer")
    bad_zone = client.put(
        "/api/me/schedule/", {"timezone": "Mars/Olympus", "weekly": []}, format="json"
    )
    assert bad_zone.status_code == 400
    backwards = client.put(
        "/api/me/schedule/",
        {"timezone": "UTC", "weekly": [{"weekday": 0, "start": "12:00", "end": "09:00"}]},
        format="json",
    )
    assert backwards.status_code == 400
    assert client.get("/api/me/schedule/").json() == {
        "timezone": "America/Mexico_City",
        "weekly": [],
    }


def test_the_invitation_is_well_formed():
    starts = datetime(2026, 12, 9, 16, 0, tzinfo=UTC)
    interview = Interview(
        id=uuid.UUID("12345678-1234-5678-1234-567812345678"),
        title="Entrevista técnica, con el equipo; parte 1",
        duration_minutes=60,
        mode=Interview.Mode.IN_PERSON,
        location="Av. Constitución 123, Monterrey, NL",
        starts_at=starts,
        ends_at=starts + timedelta(hours=1),
        sequence=3,
    )
    ics = calendar.invitation(
        interview,
        summary=interview.title + " · Senior Backend Engineer · " + "x" * 80,
        description="Línea uno\nLínea dos",
        organizer_name='Acme "Industrial"',
        attendees=[calendar.Attendee("Lucía Torres", "lucia@example.com")],
    )
    lines = ics.split("\r\n")
    assert ics.endswith("\r\n")
    assert "\n" not in ics.replace("\r\n", "")
    assert all(len(line.encode()) <= 75 for line in lines)
    assert "DTSTART:20261209T160000Z" in lines
    assert "DTEND:20261209T170000Z" in lines
    assert "SEQUENCE:3" in lines
    unfolded = ics.replace("\r\n ", "")
    assert "SUMMARY:Entrevista técnica\\, con el equipo\\; parte 1" in unfolded
    assert "DESCRIPTION:Línea uno\\nLínea dos" in unfolded
    assert "LOCATION:Av. Constitución 123\\, Monterrey\\, NL" in unfolded
    assert "ORGANIZER;CN=\"Acme 'Industrial'\":mailto:" in unfolded
