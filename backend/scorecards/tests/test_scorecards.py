"""Scorecards: each interviewer judges alone and in writing, and reads the others
only after sending their own."""

import json
from datetime import timedelta

import pytest
from django.utils import timezone

from candidates.models import Notification
from events.models import OutboxEvent
from interviews.models import Interview, PanelSeat
from interviews.tests.test_interviews import ask, book, free
from scorecards import services
from tenancy.context import tenant_context

pytestmark = pytest.mark.django_db

COMPETENCIES = [
    {"name": "Diseño de APIs", "guidance": "Versionado, errores, paginación."},
    {"name": "Comunicación", "guidance": ""},
]


@pytest.fixture
def held(acme, open_job, applied, hours):
    """Lucía's interview with the interviewer and the recruiter, already over."""
    recruiter = acme.client("recruiter")
    assert (
        recruiter.put(
            f"/api/jobs/{open_job['id']}/competencies/", COMPETENCIES, format="json"
        ).status_code
        == 200
    )
    application, token = applied["Lucía"]
    interview = ask(acme, application).json()
    assert book(token, interview["id"], free(token, interview["id"])[0]).status_code == 200
    with tenant_context(acme.company.id):
        start = timezone.now() - timedelta(hours=2)
        end = start + timedelta(hours=1)
        Interview.objects.filter(pk=interview["id"]).update(starts_at=start, ends_at=end)
        PanelSeat.objects.filter(interview_id=interview["id"]).update(starts_at=start, ends_at=end)
    return application, interview


def mine(client, interview) -> dict:
    response = client.get(f"/api/interviews/{interview['id']}/scorecard/")
    assert response.status_code == 200, response.json()
    return response.json()


def filled(card: dict, score: int = 3, recommendation: str = "yes") -> dict:
    return {
        "ratings": [
            {
                "competency": r["competency"],
                "score": score,
                "justification": f"Evidencia {r['name']}",
            }
            for r in card["ratings"]
        ],
        "recommendation": recommendation,
        "summary": "Sólida en backend.",
    }


def send(client, interview, score: int = 3, recommendation: str = "yes"):
    card = mine(client, interview)
    return client.post(
        f"/api/interviews/{interview['id']}/scorecard/submit/",
        filled(card, score, recommendation),
        format="json",
    )


def panel_view(client, application) -> dict:
    response = client.get(f"/api/applications/{application['id']}/scorecards/")
    assert response.status_code == 200, response.json()
    return response.json()


def test_the_job_says_what_its_interviews_judge(acme, open_job):
    recruiter = acme.client("recruiter")
    saved = recruiter.put(f"/api/jobs/{open_job['id']}/competencies/", COMPETENCIES, format="json")
    assert [c["name"] for c in saved.json()] == ["Diseño de APIs", "Comunicación"]
    assert recruiter.get(f"/api/jobs/{open_job['id']}/competencies/").json() == saved.json()
    # Interviewers judge them in a scorecard; they don't edit the job.
    interviewer = acme.client("interviewer")
    assert interviewer.get(f"/api/jobs/{open_job['id']}/competencies/").status_code == 403
    refused = acme.client("hiring_manager").put(
        f"/api/jobs/{open_job['id']}/competencies/", [], format="json"
    )
    assert refused.status_code == 403


def test_a_scorecard_starts_with_the_jobs_competencies_and_saves_as_written(acme, held):
    _application, interview = held
    interviewer = acme.client("interviewer")
    card = mine(interviewer, interview)
    assert card["status"] == "draft"
    assert [r["name"] for r in card["ratings"]] == ["Diseño de APIs", "Comunicación"]

    first = card["ratings"][0]["competency"]
    saved = interviewer.put(
        f"/api/interviews/{interview['id']}/scorecard/",
        {"ratings": [{"competency": first, "score": 4}]},
        format="json",
    ).json()
    assert saved["ratings"][0]["score"] == 4
    assert saved["ratings"][0]["justification"] == ""


def test_no_score_without_its_reason(acme, held):
    _application, interview = held
    interviewer = acme.client("interviewer")
    card = mine(interviewer, interview)
    payload = filled(card)
    payload["ratings"][1]["justification"] = "   "
    refused = interviewer.post(
        f"/api/interviews/{interview['id']}/scorecard/submit/", payload, format="json"
    )
    assert refused.status_code == 409
    assert refused.json()["code"] == "scorecard_incomplete"
    assert refused.json()["ratings"] == {str(card["ratings"][1]["competency"]): "justification"}

    payload = filled(card, recommendation="")
    refused = interviewer.post(
        f"/api/interviews/{interview['id']}/scorecard/submit/", payload, format="json"
    )
    assert refused.json()["recommendation"] == "missing"


def test_nobody_reads_the_others_before_sending_their_own(acme, held):
    application, interview = held
    interviewer, recruiter = acme.client("interviewer"), acme.client("recruiter")
    mine(interviewer, interview)  # a draft of their own
    assert send(recruiter, interview, score=2, recommendation="no").status_code == 200

    # The interviewer still owes theirs: only their own draft, by any way in.
    waiting = panel_view(interviewer, application)
    assert waiting["owed"] is True
    assert [card["interviewer_name"] for card in waiting["scorecards"]] == ["Interviewer Acme"]
    assert "Recruiter Acme" not in json.dumps(waiting["scorecards"])
    assert mine(interviewer, interview)["interviewer_name"] == "Interviewer Acme"

    # Someone who reads without being on the panel sees what was sent, not drafts.
    outside = panel_view(acme.client("admin"), application)
    assert outside["owed"] is False
    assert [card["interviewer_name"] for card in outside["scorecards"]] == ["Recruiter Acme"]

    assert send(interviewer, interview, score=4).status_code == 200
    after = panel_view(interviewer, application)
    assert after["owed"] is False
    assert {card["interviewer_name"] for card in after["scorecards"]} == {
        "Interviewer Acme",
        "Recruiter Acme",
    }
    assert after["progress"][0]["waiting"] == []


def test_scorecards_wait_for_the_interview(acme, held):
    _application, interview = held
    with tenant_context(acme.company.id):
        later = timezone.now() + timedelta(days=1)
        Interview.objects.filter(pk=interview["id"]).update(starts_at=later)
    refused = send(acme.client("interviewer"), interview)
    assert refused.status_code == 409
    assert refused.json()["code"] == "interview_not_held"


def test_a_correction_keeps_what_was_sent(acme, held):
    _application, interview = held
    interviewer = acme.client("interviewer")
    sent = send(interviewer, interview, score=2).json()
    again = interviewer.put(
        f"/api/interviews/{interview['id']}/scorecard/", {"summary": "x"}, format="json"
    )
    assert again.json()["code"] == "scorecard_submitted"

    payload = {**filled(sent, score=3), "reason": "Confundí la escala en Comunicación."}
    corrected = interviewer.post(
        f"/api/interviews/{interview['id']}/scorecard/correct/", payload, format="json"
    ).json()

    assert [r["score"] for r in corrected["ratings"]] == [3, 3]
    [earlier] = corrected["history"]
    assert [r["score"] for r in earlier["ratings"]] == [2, 2]
    assert earlier["reason"] == "Confundí la escala en Comunicación."
    with tenant_context(acme.company.id):
        assert OutboxEvent.objects.filter(type="scorecard.corrected").count() == 1
        # The log says a scorecard came in, never what it says.
        submitted = OutboxEvent.objects.get(type="scorecard.submitted")
        assert "recommendation" not in submitted.payload


def test_only_the_panel_writes_them(acme, held):
    _application, interview = held
    response = acme.client("admin").get(f"/api/interviews/{interview['id']}/scorecard/")
    assert response.status_code == 403


def test_the_board_counts_what_came_in(acme, open_job, held):
    application, interview = held
    send(acme.client("recruiter"), interview)
    cards = acme.client("recruiter").get(f"/api/jobs/{open_job['id']}/applications/").json()
    lucia = next(card for card in cards if card["id"] == application["id"])
    assert lucia["scorecards"] == {"expected": 2, "sent": 1}
    others = [card for card in cards if card["id"] != application["id"]]
    assert all(card["scorecards"] is None for card in others)


def test_a_day_later_whoever_owes_one_is_reminded(acme, held, deliver):
    _application, interview = held
    send(acme.client("recruiter"), interview)
    with tenant_context(acme.company.id):
        ended = Interview.objects.get(pk=interview["id"]).ends_at
        assert services.remind_due(now=ended + timedelta(hours=2)) == 0
        assert services.remind_due(now=ended + timedelta(hours=25)) == 1
        assert services.remind_due(now=ended + timedelta(hours=26)) == 0
    deliver()
    with tenant_context(acme.company.id):
        [due] = Notification.objects.filter(kind="scorecard_due")
        assert due.recipient_id == acme.people["interviewer"].id
