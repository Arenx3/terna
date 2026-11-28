"""Recruiters correcting a verdict: with a reason, on the record, and on the board."""

import asyncio
import json
from io import StringIO

import pytest
from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.core.management import call_command

from candidates.realtime import board_group
from demo.resumes import resume_pdf
from events.models import AuditEvent, EventType
from jobs.models import Job, Requirement
from screening import services, tasks
from screening.models import Screening, VerdictOverride
from screening.tests.test_screenings import RESUME, by_text, url
from tenancy.context import tenant_context

pytestmark = pytest.mark.django_db

KUBERNETES = "Kubernetes in production"
REASON = "Only ran it in staging; production was another team."


# The requirement each test corrects, by application: looked up once, as a recruiter,
# so other roles can try their own requests against it.
KUBERNETES_ID: dict[int, int] = {}


@pytest.fixture
def screened(acme, open_job, visitor, instant, deliver) -> dict:
    assert visitor.apply(visitor.upload(resume_pdf(RESUME))).status_code == 202
    deliver()
    recruiter = acme.client("recruiter")
    application = recruiter.get(f"/api/jobs/{open_job['id']}/applications/").json()[0]
    screening = recruiter.get(url(application)).json()
    KUBERNETES_ID[application["id"]] = requirement_id(screening, KUBERNETES)
    return application


def requirement_id(screening: dict, text: str) -> int:
    return by_text(screening)[text]["id"]


def override_url(application: dict, requirement: int) -> str:
    return url(application, f"requirements/{requirement}/override/")


def correct(client, application: dict, verdict: str = "partial", reason: str = REASON):
    return client.put(
        override_url(application, KUBERNETES_ID[application["id"]]),
        {"verdict": verdict, "reason": reason},
        format="json",
    )


def test_a_recruiter_corrects_a_verdict_and_both_stay_visible(acme, screened):
    recruiter = acme.client("recruiter")
    before = recruiter.get(url(screened)).json()
    assert by_text(before)[KUBERNETES]["verdict"] == "meets"

    response = correct(recruiter, screened)
    assert response.status_code == 200
    after = response.json()
    kubernetes = by_text(after)[KUBERNETES]
    assert (kubernetes["verdict"], kubernetes["suggested"]) == ("partial", "meets")
    assert kubernetes["override"]["reason"] == REASON
    assert kubernetes["override"]["suggested"] == "meets"
    assert kubernetes["override"]["by"]["name"] == acme.people["recruiter"].full_name
    assert kubernetes["evidence"]  # Terna's evidence is still there to look at
    # The summary counts the person's verdict.
    assert (after["must_meets"], after["must_partial"], after["overrides"]) == (1, 1, 1)


def test_a_correction_without_a_reason_is_refused(acme, screened):
    recruiter = acme.client("recruiter")
    for reason in ("", "   "):
        response = correct(recruiter, screened, reason=reason)
        assert response.status_code == 400
        assert "reason" in response.json()
    screening = recruiter.get(url(screened)).json()
    assert by_text(screening)[KUBERNETES]["override"] is None


def test_the_board_and_the_audit_log_hear_about_it(acme, open_job, screened, deliver):
    layer = get_channel_layer()
    channel = async_to_sync(layer.new_channel)()
    async_to_sync(layer.group_add)(board_group(acme.company.id, open_job["id"]), channel)

    correct(acme.client("recruiter"), screened)
    deliver()

    async def heard() -> dict:
        return await asyncio.wait_for(layer.receive(channel), 1)

    update = async_to_sync(heard)()
    assert update["event"] == EventType.SCREENING_OVERRIDDEN
    assert update["application"]["screening"]["must_meets"] == 1
    assert update["by"]["name"] == acme.people["recruiter"].full_name
    board = acme.client("recruiter").get(f"/api/jobs/{open_job['id']}/applications/").json()
    assert board[0]["screening"]["must_partial"] == 1
    with tenant_context(acme.company.id):
        event = AuditEvent.objects.get(type=EventType.SCREENING_OVERRIDDEN)
    assert event.actor_name == acme.people["recruiter"].full_name
    assert event.payload["requirement"] == KUBERNETES
    assert (event.payload["suggested"], event.payload["verdict"]) == ("meets", "partial")
    assert event.payload["reason"] == REASON


def test_only_admins_and_recruiters_correct_and_the_hiring_manager_sees_it(
    acme, globex, open_job, screened
):
    with tenant_context(acme.company.id):
        Job.objects.filter(pk=open_job["id"]).update(hiring_manager=acme.people["hiring_manager"])
    manager = acme.client("hiring_manager")
    assert correct(manager, screened).status_code == 403
    assert correct(acme.client("interviewer"), screened).status_code == 403
    assert correct(acme.client("admin"), screened).status_code == 200
    # The hiring manager reads it, with who decided and why.
    seen = by_text(manager.get(url(screened)).json())[KUBERNETES]
    assert seen["override"]["by"]["name"] == acme.people["admin"].full_name
    # Another company can't reach it at all.
    assert correct(globex.client("admin"), screened).status_code == 404


def test_a_correction_outlives_screening_again(acme, screened):
    recruiter = acme.client("recruiter")
    correct(recruiter, screened)
    with tenant_context(acme.company.id):
        services.schedule_screenings([screened["id"]])
    assert tasks.screen_application(str(acme.company.id), screened["id"]) == "ready"
    screening = recruiter.get(url(screened)).json()
    assert by_text(screening)[KUBERNETES]["verdict"] == "partial"
    assert screening["must_meets"] == 1


def test_editing_the_requirement_retires_its_correction(acme, open_job, screened, deliver):
    recruiter = acme.client("recruiter")
    correct(recruiter, screened)
    job = recruiter.get(f"/api/jobs/{open_job['id']}/").json()
    requirements = [
        {**r, "text": "Kubernetes in production, on call"} if r["text"] == KUBERNETES else r
        for r in job["requirements"]
    ]
    recruiter.patch(f"/api/jobs/{open_job['id']}/", {"requirements": requirements}, format="json")
    deliver()
    edited = by_text(recruiter.get(url(screened)).json())["Kubernetes in production, on call"]
    # It judged another sentence: Terna's suggestion stands until someone decides again.
    assert edited["override"] is None
    assert edited["verdict"] == edited["suggested"]


def test_withdrawing_goes_back_to_the_suggestion(acme, screened, deliver):
    recruiter = acme.client("recruiter")
    correct(recruiter, screened)
    screening = recruiter.get(url(screened)).json()
    response = recruiter.delete(override_url(screened, requirement_id(screening, KUBERNETES)))
    assert response.status_code == 200
    kubernetes = by_text(response.json())[KUBERNETES]
    assert (kubernetes["verdict"], kubernetes["override"]) == ("meets", None)
    assert response.json()["must_meets"] == 2
    deliver()
    with tenant_context(acme.company.id):
        assert AuditEvent.objects.filter(type=EventType.SCREENING_OVERRIDE_WITHDRAWN).exists()


def test_nothing_to_correct_before_the_screening_finishes(acme, screened):
    with tenant_context(acme.company.id):
        Screening.objects.update(status=Screening.Status.PENDING)
        requirement = Requirement.objects.get(text=KUBERNETES)
    response = acme.client("recruiter").put(
        override_url(screened, requirement.id),
        {"verdict": "meets", "reason": "Seen in the interview."},
        format="json",
    )
    assert response.status_code == 409
    assert response.json()["code"] == "screening_not_ready"


def test_corrections_become_labeled_cases_without_personal_data(acme, screened):
    correct(acme.client("recruiter"), screened)
    out, err = StringIO(), StringIO()
    call_command("export_screening_cases", stdout=out, stderr=err)
    [line] = out.getvalue().splitlines()
    case = json.loads(line)
    assert case["requirement"] == {"text": KUBERNETES, "kind": "must"}
    assert (case["suggested"], case["decided"]) == ("meets", "partial")
    assert any("EKS clusters" in passage["text"] for passage in case["passages"])
    # Redacted: no name, no email, and the free-text reason stays out.
    assert "Lucía" not in line
    assert "example.com" not in line
    assert REASON not in line
    assert "1 labeled case" in err.getvalue()
    with tenant_context(acme.company.id):
        assert VerdictOverride.objects.count() == 1
