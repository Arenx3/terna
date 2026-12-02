"""The candidate portal: one person's applications at one company, from a signed link,
told as public steps, with nothing the team thinks about them."""

import json
import re
from datetime import timedelta

import pytest
from django.core import mail
from django.utils import timezone
from rest_framework.test import APIClient

from candidates import portal
from candidates.tests.conftest import PDF, Visitor
from events.models import OutboxEvent
from messaging.models import EmailMessage
from tenancy.context import tenant_context

pytestmark = pytest.mark.django_db


@pytest.fixture
def application(acme, open_job, visitor, instant):
    assert (
        visitor.apply(visitor.upload(PDF), headers={"HTTP_ACCEPT_LANGUAGE": "es"}).status_code
        == 202
    )
    return acme.client("recruiter").get(f"/api/jobs/{open_job['id']}/applications/").json()[0]


@pytest.fixture
def stages(acme, open_job):
    found = acme.client("recruiter").get(f"/api/jobs/{open_job['id']}/").json()["stages"]
    return {stage["kind"]: stage["id"] for stage in reversed(found)}


def link_in(message) -> str:
    return re.search(r"/portal/(\S+)", message.body).group(1)


def portal_token(team, deliver, email: str = "lucia@example.com") -> str:
    """The link from the confirmation email, as the candidate gets it."""
    deliver()
    [confirmation] = [
        m
        for m in mail.outbox
        if "/portal/" in m.body and m.to == [email] and team.company.name in m.body
    ]
    return link_in(confirmation)


def open_portal(token: str, client: APIClient | None = None):
    return (client or APIClient()).get(f"/api/portal/{token}/")


def move(acme, application, stage_id: int, **extra) -> dict:
    current = acme.client("recruiter").get(f"/api/applications/{application['id']}/").json()
    response = acme.client("recruiter").post(
        f"/api/applications/{application['id']}/move/",
        {"stage": stage_id, "from_stage": current["stage"]["id"], **extra},
        format="json",
    )
    assert response.status_code == 200, response.json()
    return response.json()


def test_the_confirmation_brings_the_link_and_the_team_never_holds_it(acme, application, deliver):
    token = portal_token(acme, deliver)

    page = open_portal(token)
    assert page.status_code == 200
    assert page.json()["company"] == {"name": "Acme", "slug": acme.company.slug}
    assert page.json()["first_name"] == "Lucía"
    [mine] = page.json()["applications"]
    assert mine["step"] == "received"
    assert mine["job"]["title"] == "Senior Backend Engineer"
    assert mine["can_withdraw"] is True
    assert mine["answers"] is None
    assert mine["outcome"] is None

    # Made as the email went out: what the team keeps and reads has no link in it.
    with tenant_context(acme.company.id):
        [kept] = EmailMessage.objects.all()
    assert "{{ portal.url }}" in kept.body
    emails = acme.client("recruiter").get(f"/api/applications/{application['id']}/emails/")
    assert "/portal/" not in emails.content.decode()


def test_a_link_shows_its_person_at_its_company_and_nothing_else(
    acme, globex, application, open_job, job_payload, instant, deliver
):
    other = Visitor(acme, open_job)
    other.apply(other.upload(PDF), full_name="Mario Ruiz", email="mario@example.com")
    elsewhere = globex.client("recruiter").post("/api/jobs/", job_payload(), format="json").json()
    globex.client("recruiter").post(f"/api/jobs/{elsewhere['id']}/publish/")
    same_person = Visitor(globex, elsewhere)
    same_person.apply(same_person.upload(PDF))
    token = portal_token(acme, deliver)

    page = open_portal(token).json()
    assert page["company"]["name"] == "Acme"
    assert [a["id"] for a in page["applications"]] == [application["id"]]
    assert "Mario" not in json.dumps(page)

    assert open_portal(token[:-2] + "xx").status_code == 404
    assert open_portal("not-a-link").status_code == 404


def test_an_expired_link_says_so_and_a_new_one_can_be_sent(acme, application, deliver, monkeypatch):
    token = portal_token(acme, deliver)
    mail.outbox.clear()
    monkeypatch.setattr(portal, "VALID_FOR", timedelta(seconds=-1))

    expired = open_portal(token)
    assert expired.status_code == 410
    assert expired.json()["code"] == "portal_link_expired"

    assert APIClient().post(f"/api/portal/{token}/renew/").status_code == 202
    deliver()
    [fresh] = mail.outbox
    assert fresh.to == ["lucia@example.com"]
    monkeypatch.setattr(portal, "VALID_FOR", timedelta(days=30))
    assert open_portal(link_in(fresh)).status_code == 200
    assert APIClient().post("/api/portal/forged/renew/").status_code == 404


def test_the_portal_never_tells_what_the_team_thinks(acme, application, stages, deliver):
    token = portal_token(acme, deliver)
    recruiter = acme.client("recruiter")
    recruiter.post(
        f"/api/applications/{application['id']}/comments/",
        {"body": "Pide demasiado; no avanzar."},
        format="json",
    )
    move(acme, application, stages["screening"])

    page = open_portal(token).json()
    [mine] = page["applications"]
    assert mine["step"] == "in_review"
    assert set(mine) == {
        "id",
        "job",
        "applied_at",
        "step",
        "since",
        "outcome",
        "closing",
        "answers",
        "interviews",
        "can_withdraw",
    }
    told = json.dumps(page)
    for secret in ("demasiado", "Recruiter Acme", "screening", "score", "verdict", "evidence"):
        assert secret not in told


def test_a_rejection_shows_once_its_message_reaches_them(acme, application, stages, deliver):
    token = portal_token(acme, deliver)
    move(acme, application, stages["interview"])
    move(acme, application, stages["rejected"], reason="other_candidate", note="Eligieron a otra")
    recruiter = acme.client("recruiter")
    draft = recruiter.get(
        f"/api/applications/{application['id']}/emails/draft/", {"kind": "rejection"}
    ).json()
    recruiter.post(
        f"/api/applications/{application['id']}/emails/",
        {"kind": "rejection", "subject": draft["subject"], "body": draft["body"]},
        format="json",
    )

    # Written but not sent yet: the portal doesn't break the news first.
    [waiting] = open_portal(token).json()["applications"]
    assert (waiting["step"], waiting["outcome"], waiting["can_withdraw"]) == (
        "interview",
        None,
        False,
    )

    deliver()
    [told] = open_portal(token).json()["applications"]
    assert (told["step"], told["outcome"]) == ("finished", "not_selected")
    assert told["closing"]["subject"] == "Sobre tu postulación a Senior Backend Engineer"
    assert "Eligieron a otra" not in json.dumps(told)


def test_a_rejection_without_a_message_still_ends(acme, application, stages, deliver):
    token = portal_token(acme, deliver)
    move(acme, application, stages["rejected"], reason="requirements")

    [mine] = open_portal(token).json()["applications"]
    assert (mine["step"], mine["outcome"], mine["closing"]) == ("finished", "not_selected", None)


def test_a_candidate_withdraws(acme, application, deliver):
    token = portal_token(acme, deliver)
    later = timezone.now() + timedelta(days=1)
    acme.client("recruiter").post(
        f"/api/applications/{application['id']}/emails/",
        {"kind": "interview_invitation", "subject": "Hola", "body": "Hola", "scheduled_for": later},
        format="json",
    )
    withdraw = f"/api/portal/{token}/applications/{application['id']}/withdraw/"

    response = APIClient().post(withdraw)

    assert response.status_code == 200
    [mine] = response.json()["applications"]
    assert (mine["step"], mine["outcome"], mine["can_withdraw"]) == ("finished", "withdrawn", False)
    team_view = acme.client("recruiter").get(f"/api/applications/{application['id']}/").json()
    assert team_view["stage"]["kind"] == "rejected"
    assert team_view["rejection_reason"] == "withdrew"
    with tenant_context(acme.company.id):
        event = OutboxEvent.objects.get(type="application.withdrawn")
        assert (event.actor_id, event.actor_name) == (None, "Lucía Torres")
        # Nothing more goes out about an application they left.
        assert EmailMessage.objects.get(kind="interview_invitation").status == "canceled"

    again = APIClient().post(withdraw)
    assert again.status_code == 409
    assert again.json()["code"] == "application_finished"
    assert APIClient().post(f"/api/portal/{token}/applications/999999/withdraw/").status_code == 404


def test_pending_questions_open_from_the_portal(acme, application, open_job, deliver):
    token = portal_token(acme, deliver)
    recruiter = acme.client("recruiter")
    recruiter.patch(
        f"/api/jobs/{open_job['id']}/",
        {"questions": [{"text": "Why us?", "formats": ["text"]}]},
        format="json",
    )
    assert (
        recruiter.post(f"/api/applications/{application['id']}/answers/invite/").status_code == 201
    )

    [mine] = open_portal(token).json()["applications"]
    assert mine["answers"]["status"] == "invited"
    answers = APIClient().get(f"/api/answers/{mine['answers']['token']}/")
    assert answers.status_code == 200
    assert answers.json()["questions"][0]["text"] == "Why us?"
    # The same on every visit, and only as Terna signed it.
    assert (
        open_portal(token).json()["applications"][0]["answers"]["token"] == mine["answers"]["token"]
    )
    assert APIClient().get(f"/api/answers/{mine['answers']['token']}x/").status_code == 404


def test_asking_for_the_link_never_tells_who_applied(acme, application, deliver):
    deliver()
    mail.outbox.clear()
    ask = f"/api/careers/{acme.company.slug}/portal-link/"

    unknown = APIClient().post(ask, {"email": "nadie@example.com"}, format="json")
    known = APIClient().post(ask, {"email": "LUCIA@example.com"}, format="json")
    again = APIClient().post(ask, {"email": "lucia@example.com"}, format="json")

    assert unknown.status_code == known.status_code == again.status_code == 202
    assert unknown.json() == known.json()
    deliver()
    [sent] = mail.outbox  # one, however many times it was asked for in a few minutes
    assert sent.to == ["lucia@example.com"]
    assert sent.subject == "Tu enlace para seguir tu proceso en Acme"
    assert open_portal(link_in(sent)).status_code == 200
