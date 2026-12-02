"""Calibration: an interviewer's scores against the rest of the panel's, on the same
candidates and competencies, with the scores behind it."""

from datetime import timedelta

import pytest
from django.utils import timezone

from candidates.models import Application, Candidate
from interviews.models import Interview, PanelSeat
from scorecards import calibration
from scorecards.models import Scorecard
from tenancy.context import tenant_context

pytestmark = pytest.mark.django_db

COMPETENCIES = ("Diseño de APIs", "Comunicación")


@pytest.fixture
def job(acme, job_payload):
    return acme.client("recruiter").post("/api/jobs/", job_payload(), format="json").json()


def interviewed(acme, job, candidates: int, scores: dict[str, int]) -> None:
    """`candidates` people interviewed by a panel; `scores` per role, the same on
    every competency."""
    start = timezone.now() - timedelta(days=1)
    with tenant_context(acme.company.id):
        for index in range(candidates):
            person = Candidate.objects.create(
                full_name=f"Persona {index}", email=f"persona{index}@example.com"
            )
            application = Application.objects.create(
                job_id=job["id"], candidate=person, stage_id=job["stages"][0]["id"]
            )
            interview = Interview.objects.create(
                application=application,
                title="Técnica",
                duration_minutes=60,
                mode="video",
                window_starts_at=start - timedelta(days=1),
                window_ends_at=start + timedelta(days=1),
                status=Interview.Status.SCHEDULED,
                starts_at=start,
                ends_at=start + timedelta(hours=1),
            )
            for role, score in scores.items():
                user = acme.people[role]
                PanelSeat.objects.create(interview=interview, user=user)
                Scorecard.objects.create(
                    interview=interview,
                    interviewer=user,
                    interviewer_name=user.full_name,
                    status=Scorecard.Status.SUBMITTED,
                    recommendation="yes",
                    submitted_at=timezone.now(),
                    ratings=[
                        {"competency": n, "name": name, "score": score, "justification": "x"}
                        for n, name in enumerate(COMPETENCIES)
                    ],
                )


def row(response, name: str) -> dict:
    return next(person for person in response.json()["interviewers"] if person["name"] == name)


def test_someone_a_point_below_the_panel_shows_as_minus_one(acme, job):
    interviewed(acme, job, 6, {"interviewer": 2, "recruiter": 3, "admin": 3})

    response = acme.client("recruiter").get("/api/calibration/")

    harsh = row(response, "Interviewer Acme")
    assert harsh["shared"] == 6
    assert harsh["needed"] == 0
    assert harsh["deviation"]["mean"] == pytest.approx(-1.0)
    assert harsh["deviation"]["n"] == 12
    assert harsh["deviation"]["low"] <= -1.0 <= harsh["deviation"]["high"]
    assert [c["name"] for c in harsh["competencies"]] == sorted(COMPETENCIES)
    assert all(c["deviation"]["mean"] == pytest.approx(-1.0) for c in harsh["competencies"])
    # Against a panel with someone harsh in it, the others look a little soft.
    assert row(response, "Recruiter Acme")["deviation"]["mean"] == pytest.approx(0.5)


def test_without_enough_candidates_there_is_no_conclusion(acme, job):
    interviewed(acme, job, 3, {"interviewer": 1, "recruiter": 4})

    harsh = row(acme.client("recruiter").get("/api/calibration/"), "Interviewer Acme")

    assert harsh["shared"] == 3
    assert harsh["needed"] == calibration.MIN_SHARED - 3
    assert harsh["deviation"] is None
    assert harsh["competencies"] == []


def test_each_deviation_rests_on_scorecards_you_can_open(acme, job):
    interviewed(acme, job, 5, {"interviewer": 2, "recruiter": 3, "admin": 3})
    user = acme.people["interviewer"].id

    evidence = acme.client("recruiter").get(f"/api/calibration/{user}/").json()

    assert len(evidence) == 5 * len(COMPETENCIES)
    first = evidence[0]
    assert (first["score"], first["consensus"], first["difference"]) == (2, 3.0, -1.0)
    assert first["job_id"] == job["id"]
    with tenant_context(acme.company.id):
        card = Scorecard.objects.get(pk=first["scorecard_id"])
        assert card.interviewer_id == user
        assert card.interview.application_id == first["application_id"]


def test_each_person_sees_only_their_own_unless_they_manage(acme, job):
    interviewed(acme, job, 5, {"interviewer": 2, "recruiter": 3, "admin": 3})
    interviewer = acme.client("interviewer")

    own = interviewer.get("/api/calibration/").json()["interviewers"]
    assert [person["name"] for person in own] == ["Interviewer Acme"]
    recruiter_id = acme.people["recruiter"].id
    assert interviewer.get(f"/api/calibration/{recruiter_id}/").status_code == 404
    everyone = acme.client("admin").get("/api/calibration/").json()["interviewers"]
    assert len(everyone) == 3


def test_a_job_narrows_it(acme, job, job_payload):
    interviewed(acme, job, 5, {"interviewer": 2, "recruiter": 3})
    other = acme.client("recruiter").post("/api/jobs/", job_payload(), format="json").json()

    narrowed = acme.client("recruiter").get("/api/calibration/", {"job": other["id"]})

    assert narrowed.json()["interviewers"] == []
