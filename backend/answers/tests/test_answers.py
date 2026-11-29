"""Screening questions: configured per job, sent through a private link, answered there."""

import re
from datetime import timedelta

import pytest
from django.core import mail
from django.utils import timezone

from answers.models import AnswerRequest
from events.models import AuditEvent, EventType
from tenancy.context import tenant_context

pytestmark = pytest.mark.django_db

QUESTIONS = [
    {"text": "Tell us about a system you're proud of.", "formats": ["text", "audio", "video"]},
    {"text": "Show us how you explain a trade-off.", "formats": ["video"], "max_seconds": 90},
    {"text": "Why this job?", "formats": ["text"], "max_chars": 200},
]


@pytest.fixture
def job(acme, job_payload):
    client = acme.client("recruiter")
    job = client.post("/api/jobs/", job_payload(questions=QUESTIONS), format="json").json()
    client.post(f"/api/jobs/{job['id']}/publish/")
    return job


@pytest.fixture
def application(acme, job, instant, deliver):
    from candidates.tests.conftest import Visitor

    visitor = Visitor(acme, job)
    assert visitor.apply(visitor.upload(b"%PDF-1.4 minimal")).status_code == 202
    deliver()
    return acme.client("recruiter").get(f"/api/jobs/{job['id']}/applications/").json()[0]


def invite(acme, application, role="recruiter"):
    return acme.client(role).post(f"/api/applications/{application['id']}/answers/invite/")


def token_from_mail() -> str:
    [message] = [m for m in mail.outbox if "/answers/" in m.body][-1:]
    return re.search(r"/answers/(\S+)", message.body).group(1)


def public(client, token: str, suffix: str = "") -> str:
    return f"/api/answers/{token}/{suffix}"


def test_questions_are_part_of_the_job(acme, job):
    questions = acme.client("recruiter").get(f"/api/jobs/{job['id']}/").json()["questions"]
    assert [q["text"] for q in questions] == [q["text"] for q in QUESTIONS]
    assert questions[1]["formats"] == ["video"]
    assert questions[0]["prep_seconds"] == 30


@pytest.mark.parametrize("formats", [[], ["fax"]])
def test_a_question_needs_known_formats(acme, job_payload, formats):
    response = acme.client("recruiter").post(
        "/api/jobs/",
        job_payload(questions=[{"text": "Hello?", "formats": formats}]),
        format="json",
    )
    assert response.status_code == 400


def test_inviting_sends_a_private_link_and_shows_on_the_board(acme, job, application, deliver):
    response = invite(acme, application)
    assert response.status_code == 201
    assert response.json()["status"] == "invited"
    deliver()
    token = token_from_mail()
    board = acme.client("recruiter").get(f"/api/jobs/{job['id']}/applications/").json()
    assert board[0]["answers"] == {"status": "invited", "expired": False}
    with tenant_context(acme.company.id):
        assert AuditEvent.objects.filter(type=EventType.ANSWERS_INVITED).exists()
        assert AnswerRequest.objects.get().token_hash != token  # only the hash is kept

    page = acme.client("recruiter").__class__().get(public(None, token))
    assert page.status_code == 200
    assert page.json()["first_name"] == "Lucía"
    assert len(page.json()["questions"]) == 3


def test_formats_are_enforced_by_the_api(acme, application, deliver):
    invite(acme, application)
    deliver()
    token = token_from_mail()
    from rest_framework.test import APIClient

    visitor = APIClient()
    questions = visitor.get(public(None, token)).json()["questions"]
    first, video_only, short = (q["id"] for q in questions)

    def answer(question_id, fmt, text="I built the billing system."):
        return visitor.put(
            public(None, token, f"questions/{question_id}/"),
            {"format": fmt, "text": text},
            format="json",
        )

    assert answer(first, "text").status_code == 200
    refused = answer(video_only, "text")
    assert refused.status_code == 400
    assert refused.json()["code"] == "format_not_allowed"
    assert answer(first, "audio").status_code == 400  # recordings are uploaded first
    assert answer(short, "text", "x" * 201).status_code == 400


def test_sending_needs_every_answer_and_then_closes(acme, job, application, deliver):
    invite(acme, application)
    deliver()
    token = token_from_mail()
    from rest_framework.test import APIClient

    visitor = APIClient()
    questions = visitor.get(public(None, token)).json()["questions"]
    visitor.put(
        public(None, token, f"questions/{questions[0]['id']}/"),
        {"format": "text", "text": "The billing system."},
        format="json",
    )
    missing = visitor.post(public(None, token, "submit/"))
    assert missing.status_code == 400

    # The video-only question is skipped here by changing it to accept text, as a
    # recruiter could; recordings arrive in #53.
    with tenant_context(acme.company.id):
        from jobs.models import Question

        Question.objects.update(formats=["text"])
    for question in questions[1:]:
        visitor.put(
            public(None, token, f"questions/{question['id']}/"),
            {"format": "text", "text": "Because of the team."},
            format="json",
        )
    sent = visitor.post(public(None, token, "submit/"))
    assert sent.status_code == 200
    assert sent.json()["status"] == "submitted"
    again = visitor.put(
        public(None, token, f"questions/{questions[0]['id']}/"),
        {"format": "text", "text": "Changed my mind."},
        format="json",
    )
    assert again.status_code == 409
    deliver()
    with tenant_context(acme.company.id):
        event = AuditEvent.objects.get(type=EventType.ANSWERS_SUBMITTED)
    assert event.actor_name == "Lucía Torres"
    board = acme.client("recruiter").get(f"/api/jobs/{job['id']}/applications/").json()
    assert board[0]["answers"]["status"] == "submitted"
    answers = acme.client("recruiter").get(f"/api/applications/{application['id']}/answers/")
    assert answers.json()["questions"][0]["answer"]["text"] == "The billing system."


def test_an_expired_link_stops_working(acme, application, deliver):
    invite(acme, application)
    deliver()
    token = token_from_mail()
    with tenant_context(acme.company.id):
        AnswerRequest.objects.update(expires_at=timezone.now() - timedelta(minutes=1))
    from rest_framework.test import APIClient

    response = APIClient().get(public(None, token))
    assert response.status_code == 410
    assert response.json()["code"] == "answers_expired"
    assert APIClient().get(public(None, "not-a-real-token")).status_code == 404


def test_inviting_again_sends_a_new_link_and_retires_the_old(acme, application, deliver):
    invite(acme, application)
    deliver()
    first = token_from_mail()
    invite(acme, application)
    deliver()
    second = token_from_mail()
    from rest_framework.test import APIClient

    assert first != second
    assert APIClient().get(public(None, first)).status_code == 404
    assert APIClient().get(public(None, second)).status_code == 200


def test_entering_a_stage_that_invites_sends_the_link(acme, job, application, deliver):
    recruiter = acme.client("recruiter")
    detail = recruiter.get(f"/api/jobs/{job['id']}/").json()
    stages = [
        {**stage, "invites_to_answer": stage["kind"] == "screening"} for stage in detail["stages"]
    ]
    recruiter.patch(f"/api/jobs/{job['id']}/", {"stages": stages}, format="json")
    screening = next(s for s in stages if s["kind"] == "screening")
    recruiter.post(
        f"/api/applications/{application['id']}/move/",
        {"stage": screening["id"], "from_stage": application["stage"]["id"]},
        format="json",
    )
    deliver()
    with tenant_context(acme.company.id):
        request = AnswerRequest.objects.get()
    assert request.status == "invited"
    assert token_from_mail()


def test_only_admins_and_recruiters_invite(acme, globex, application):
    assert invite(acme, application, "hiring_manager").status_code in (403, 404)
    assert invite(acme, application, "interviewer").status_code in (403, 404)
    assert invite(globex, application, "admin").status_code == 404
    assert invite(acme, application, "admin").status_code == 201


def test_a_job_without_questions_has_nothing_to_send(acme, job, application):
    recruiter = acme.client("recruiter")
    recruiter.patch(f"/api/jobs/{job['id']}/", {"questions": []}, format="json")
    response = invite(acme, application)
    assert response.status_code == 409
    assert response.json()["code"] == "no_questions"
