"""Blind review: in a blind job, no API response says who the candidate is."""

import asyncio
import json

import pytest
from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.core import mail

from candidates import blind
from candidates.models import Application
from candidates.realtime import board_group
from demo.resumes import resume_pdf
from events.models import AuditEvent, EventType
from tenancy.context import tenant_context

pytestmark = pytest.mark.django_db

NAME, EMAIL, PHONE = "Lucía Torres", "lucia.torres@example.com", "+52 55 5555 0100"
SCHOOL = "Tecnológico de Monterrey"
RESUME = [
    NAME,
    f"Data engineer · {EMAIL} · {PHONE}",
    "# Experience",
    "Data Engineer, Acme (Jan 2020 – Present)",
    "• Ingestion pipelines in Python and Airflow; Kubernetes in production.",
    "# Education",
    f"B.Sc. Industrial Engineering, {SCHOOL}, 2012 – 2016",
    "# Languages",
    "Spanish (native), English (C1)",
]
# Nothing that says who she is may appear, in any form.
FORBIDDEN = ("Lucía", "Lucia", "Torres", "lucia.torres", "5555 0100", "Tecnológico", "Tecnologico")


def leaks(response) -> list[str]:
    text = json.dumps(response.json(), ensure_ascii=False)
    return [word for word in FORBIDDEN if word in text]


@pytest.fixture
def blind_job(acme, open_job):
    acme.client("recruiter").patch(
        f"/api/jobs/{open_job['id']}/", {"blind_review": True}, format="json"
    )
    return open_job


@pytest.fixture
def candidate(acme, blind_job, visitor, instant, deliver) -> dict:
    """She applied, her résumé was read and screened, the team talked about her and
    wrote to her, and someone was mentioned."""
    response = visitor.apply(
        visitor.upload(resume_pdf(RESUME)), full_name=NAME, email=EMAIL, phone=PHONE
    )
    assert response.status_code == 202
    deliver()
    recruiter = acme.client("recruiter")
    application = recruiter.get(f"/api/jobs/{blind_job['id']}/applications/").json()[0]
    pk = application["id"]
    recruiter.post(
        f"/api/applications/{pk}/comments/",
        {
            "body": f"{NAME} looks strong. Call Lucía at {PHONE}.",
            "mentions": [str(acme.people["admin"].id)],
        },
        format="json",
    )
    recruiter.post(
        f"/api/applications/{pk}/emails/",
        {
            "kind": "interview_invitation",
            "subject": "Next steps",
            "body": "Hi {{ candidate.first_name }}!",
        },
        format="json",
    )
    deliver()
    return application


ENDPOINTS = (
    "/api/applications/{id}/",
    "/api/applications/{id}/timeline/",
    "/api/applications/{id}/comments/",
    "/api/applications/{id}/resume/text/",
    "/api/applications/{id}/screening/",
    "/api/applications/{id}/emails/",
    "/api/applications/{id}/emails/draft/?kind=rejection",
)


@pytest.mark.parametrize("endpoint", ENDPOINTS)
def test_no_response_about_the_candidate_identifies_her(acme, candidate, endpoint):
    response = acme.client("recruiter").get(endpoint.format(id=candidate["id"]))
    assert response.status_code == 200
    assert leaks(response) == []


def test_the_board_the_inbox_and_the_audit_log_dont_either(acme, blind_job, candidate):
    board = acme.client("recruiter").get(f"/api/jobs/{blind_job['id']}/applications/")
    assert leaks(board) == []
    [card] = board.json()
    assert card["blind"] is True
    assert len(card["alias"]) == 4
    assert card["resume"]["filename"] == "CV.pdf"

    admin = acme.client("admin")
    inbox = admin.get("/api/notifications/")
    assert inbox.json()["items"], "the mention should have notified the admin"
    assert leaks(inbox) == []
    # In the reader's language (the test team reads English).
    assert inbox.json()["items"][0]["candidate"] == f"Candidate #{card['alias']}"
    assert leaks(admin.get("/api/audit/?limit=200")) == []


def test_the_file_itself_waits_for_a_reveal(acme, candidate):
    response = acme.client("recruiter").get(f"/api/applications/{candidate['id']}/resume/")
    assert response.status_code == 403
    assert response.json()["code"] == "blind_review"


def test_live_board_updates_are_blind_too(acme, blind_job, candidate, deliver):
    layer = get_channel_layer()
    channel = async_to_sync(layer.new_channel)()
    async_to_sync(layer.group_add)(board_group(acme.company.id, blind_job["id"]), channel)
    stages = acme.client("recruiter").get(f"/api/jobs/{blind_job['id']}/").json()["stages"]
    interview = next(stage for stage in stages if stage["kind"] == "interview")
    moved = acme.client("recruiter").post(
        f"/api/applications/{candidate['id']}/move/",
        {"stage": interview["id"], "from_stage": candidate["stage"]["id"]},
        format="json",
    )
    assert leaks(moved) == []
    deliver()

    async def heard() -> dict:
        return await asyncio.wait_for(layer.receive(channel), 1)

    message = async_to_sync(heard)()
    assert message["event"] == EventType.APPLICATION_STAGE_CHANGED
    assert NAME not in json.dumps(message, ensure_ascii=False)
    assert message["application"]["blind"] is True


def test_the_resume_hides_schools_but_keeps_the_evidence_in_place(acme, candidate):
    recruiter = acme.client("recruiter")
    text = recruiter.get(f"/api/applications/{candidate['id']}/resume/text/").json()
    assert text["blind"] is True
    education = next(p for p in text["passages"] if p["section"] == "education")
    assert any(r["kind"] == "school" for r in education["redactions"])
    assert "Industrial Engineering" in education["text"]
    # Every evidence span still covers the words it highlights.
    screening = recruiter.get(f"/api/applications/{candidate['id']}/screening/").json()
    kubernetes = next(r for r in screening["requirements"] if r["text"].startswith("Kubernetes"))
    evidence = kubernetes["evidence"][0]
    words = [evidence["passage"]["text"][s:e] for s, e in evidence["spans"]]
    assert any("Kubernetes" in highlighted for highlighted in words)


def test_emails_still_reach_her_by_name(acme, candidate):
    [sent] = [m for m in mail.outbox if m.subject == "Next steps"]
    assert sent.to == [EMAIL]
    assert sent.body.startswith("Hi Lucía!")
    # The team's copy reads as her alias.
    [listed] = [
        m
        for m in acme.client("recruiter").get(f"/api/applications/{candidate['id']}/emails/").json()
        if m["subject"] == "Next steps"
    ]
    assert listed["to"] == ""
    assert listed["body"] == f"Hi Candidate #{candidate['alias']}!"


def test_the_rejection_draft_keeps_her_name_as_a_variable(acme, candidate):
    draft = acme.client("recruiter").get(
        f"/api/applications/{candidate['id']}/emails/draft/?kind=rejection"
    )
    assert "{{" in draft.json()["body"]


def test_revealing_is_explicit_recorded_and_for_managers(acme, candidate, deliver):
    url = f"/api/applications/{candidate['id']}/reveal/"
    assert acme.client("hiring_manager").post(url, {"reason": "x"}).status_code in (403, 404)
    assert acme.client("recruiter").post(url, {"reason": ""}, format="json").status_code == 400

    response = acme.client("recruiter").post(
        url, {"reason": "Moving to interviews: we need to call her."}, format="json"
    )
    assert response.status_code == 200
    profile = response.json()
    assert profile["blind"] is False
    assert profile["candidate"]["full_name"] == NAME
    assert profile["revealed"]["by"] == acme.people["recruiter"].full_name
    assert profile["revealed"]["reason"] == "Moving to interviews: we need to call her."
    # Once is enough.
    assert acme.client("recruiter").post(url, {"reason": "again"}).status_code == 409
    deliver()
    with tenant_context(acme.company.id):
        event = AuditEvent.objects.get(type=EventType.CANDIDATE_REVEALED)
    assert event.actor_name == acme.people["recruiter"].full_name
    assert event.payload["reason"] == "Moving to interviews: we need to call her."
    resume = acme.client("recruiter").get(f"/api/applications/{candidate['id']}/resume/")
    assert resume.status_code == 200


def test_turning_blind_review_on_and_off_is_recorded(acme, open_job, deliver):
    recruiter = acme.client("recruiter")
    for value in (True, False):
        job = recruiter.patch(
            f"/api/jobs/{open_job['id']}/", {"blind_review": value}, format="json"
        ).json()
        assert job["blind_review"] is value
    deliver()
    with tenant_context(acme.company.id):
        changes = list(
            AuditEvent.objects.filter(type=EventType.JOB_BLIND_REVIEW_CHANGED)
            .order_by("id")
            .values_list("payload", flat=True)
        )
    assert changes == [{"on": True}, {"on": False}]


def test_without_blind_review_nothing_is_hidden(acme, open_job, visitor, instant, deliver):
    visitor.apply(visitor.upload(resume_pdf(RESUME)), full_name=NAME, email=EMAIL)
    deliver()
    [card] = acme.client("recruiter").get(f"/api/jobs/{open_job['id']}/applications/").json()
    assert card["blind"] is False
    assert card["candidate"]["full_name"] == NAME


def test_aliases_tell_candidates_apart_without_saying_who_they_are(acme, candidate):
    with tenant_context(acme.company.id):
        application = Application.objects.select_related("job", "candidate").get()
        assert blind.label(application, "en") == f"Candidate #{candidate['alias']}"
        assert blind.code(application) != blind.code(Application(pk=application.pk + 1))
        scrubbed = blind.scrub(f"{NAME} ({EMAIL}, {PHONE}) and Lucía", application, "es")
        assert all(word not in scrubbed for word in ("Lucía", "Torres", "example", "5555"))
