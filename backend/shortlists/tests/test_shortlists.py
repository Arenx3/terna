"""The terna: three finalists side by side, shared with the hiring manager, and the
decision that closes the process for everyone, explicitly."""

from datetime import timedelta

import pytest
from django.utils import timezone

from candidates.models import Application, Notification
from candidates.tests.conftest import Visitor
from demo.resumes import resume_pdf
from events.models import EventType, OutboxEvent
from interviews.models import Interview, PanelSeat
from interviews.tests.test_interviews import ask, book, free, portal_token
from messaging.models import EmailMessage
from scorecards.tests.test_scorecards import COMPETENCIES, send
from shortlists.models import Shortlist
from tenancy.context import tenant_context

pytestmark = pytest.mark.django_db

PEOPLE = (
    ("Lucía Torres", "lucia@example.com"),
    ("Mario Ruiz", "mario@example.com"),
    ("Ana Gómez", "ana@example.com"),
    ("Iván Soto", "ivan@example.com"),
)


def resume(name: str) -> bytes:
    return resume_pdf(
        [
            name,
            "Backend Engineer · Monterrey, NL",
            "# Experience",
            "Senior Backend Engineer, Logística Norte (Jan 2017 – Present)",
            "• Python and FastAPI services; REST APIs for 2M customers.",
            "• Ran our EKS clusters in production for three years.",
            "# Languages",
            "Spanish (native), English (C1)",
        ]
    )


@pytest.fixture
def job(acme, open_job):
    """The open job, owned by the company's hiring manager."""
    manager = str(acme.people["hiring_manager"].id)
    response = acme.client("recruiter").patch(
        f"/api/jobs/{open_job['id']}/", {"hiring_manager_id": manager}, format="json"
    )
    assert response.status_code == 200, response.json()
    return open_job


@pytest.fixture
def people(acme, job, instant, deliver) -> dict[str, dict]:
    """Four applied with a real résumé, screened: {first name: application row}."""
    for name, email in PEOPLE:
        visitor = Visitor(acme, job)
        applied = visitor.apply(
            visitor.upload(resume(name)),
            {"HTTP_ACCEPT_LANGUAGE": "es"},
            full_name=name,
            email=email,
        )
        assert applied.status_code == 202
    deliver()
    rows = acme.client("recruiter").get(f"/api/jobs/{job['id']}/applications/").json()
    return {row["candidate"]["full_name"].split()[0]: row for row in rows}


def url(job: dict, suffix: str = "") -> str:
    return f"/api/jobs/{job['id']}/shortlist/{suffix}"


def put(client, job, *finalists: dict, **notes):
    return client.put(
        url(job),
        [{"application": f["id"], "note": notes.get(str(f["id"]), "")} for f in finalists],
        format="json",
    )


def shared(acme, job, people, days: int = 7) -> str:
    recruiter = acme.client("recruiter")
    assert put(recruiter, job, people["Lucía"], people["Mario"]).status_code == 200
    response = recruiter.post(url(job, "share/"), {"days": days}, format="json")
    assert response.status_code == 200, response.json()
    return response.json()["path"].removeprefix("/terna/")


def closing(client, job) -> dict:
    response = client.get(url(job, "closing/"))
    assert response.status_code == 200, response.json()
    return response.json()


def test_the_recruiter_puts_up_to_three_finalists_forward(acme, job, people):
    recruiter = acme.client("recruiter")
    empty = recruiter.get(url(job)).json()
    assert empty["finalists"] == []
    assert empty["status"] == "open"
    assert empty["can_edit"]

    saved = put(
        recruiter, job, people["Mario"], people["Lucía"], **{str(people["Mario"]["id"]): "Lidera"}
    )
    assert saved.status_code == 200, saved.json()
    terna = saved.json()
    assert [f["candidate"] for f in terna["finalists"]] == ["Mario Ruiz", "Lucía Torres"]
    assert terna["finalists"][0]["note"] == "Lidera"
    assert terna["finalists"][0]["screening"]["status"] == "ready"

    four = put(recruiter, job, *people.values())
    assert four.status_code == 400
    assert four.json()["code"] == "too_many_finalists"
    twice = put(recruiter, job, people["Lucía"], people["Lucía"])
    assert twice.status_code == 400


def test_only_who_is_still_in_the_process_can_be_a_finalist(acme, job, people):
    recruiter = acme.client("recruiter")
    with tenant_context(acme.company.id):
        rejected = Application.objects.get(pk=people["Iván"]["id"])
        rejected.stage = rejected.job.stages.get(kind="rejected")
        rejected.save(update_fields=["stage"])
    refused = put(recruiter, job, people["Lucía"], people["Iván"])
    assert refused.status_code == 400
    assert refused.json()["applications"] == [str(people["Iván"]["id"])]


def test_the_hiring_manager_sees_the_terna_once_shared_and_is_told(acme, job, people, deliver):
    manager = acme.client("hiring_manager")
    recruiter = acme.client("recruiter")
    assert put(recruiter, job, people["Lucía"]).status_code == 200
    # Work in progress: the hiring manager can't see it, nor change it.
    assert manager.get(url(job)).status_code == 404
    assert put(manager, job, people["Lucía"]).status_code == 403

    token = shared(acme, job, people)
    deliver()
    terna = manager.get(url(job)).json()
    assert [f["candidate"] for f in terna["finalists"]] == ["Lucía Torres", "Mario Ruiz"]
    assert terna["can_decide"]
    assert not terna["can_edit"]
    assert terna["path"] is None
    assert manager.get(f"/api/shortlists/{token}/").status_code == 200

    with tenant_context(acme.company.id):
        [told] = Notification.objects.filter(kind="shortlist_shared")
        assert told.recipient == acme.people["hiring_manager"]
        event = OutboxEvent.objects.get(type=EventType.SHORTLIST_SHARED)
    assert event.payload["finalists"] == [people["Lucía"]["id"], people["Mario"]["id"]]
    inbox = manager.get("/api/notifications/").json()
    assert inbox["items"][0]["job_title"] == job["title"]


def test_an_expired_or_foreign_link_opens_nothing(acme, globex, job, people):
    token = shared(acme, job, people, days=1)
    manager = acme.client("hiring_manager")
    # Not for interviewers, nor for another company, nor when edited.
    assert acme.client("interviewer").get(f"/api/shortlists/{token}/").status_code == 404
    assert globex.client("recruiter").get(f"/api/shortlists/{token}/").status_code == 404
    assert globex.client("recruiter").get(url(job)).status_code == 404
    assert manager.get(f"/api/shortlists/{token[:-2]}xx/").status_code == 404

    with tenant_context(acme.company.id):
        Shortlist.objects.update(expires_at=timezone.now() - timedelta(minutes=1))
    gone = manager.get(f"/api/shortlists/{token}/")
    assert gone.status_code == 410
    assert gone.json()["code"] == "shortlist_expired"
    # The page is gone with the link, until the recruiter shares it again.
    assert manager.get(url(job)).status_code == 404
    again = acme.client("recruiter").post(url(job, "share/"), {"days": 7}, format="json")
    assert again.status_code == 200
    assert manager.get(f"/api/shortlists/{token}/").status_code == 200


def test_the_terna_never_shows_a_score_without_its_evidence(acme, job, people, hours):
    recruiter = acme.client("recruiter")
    assert (
        recruiter.put(f"/api/jobs/{job['id']}/competencies/", COMPETENCIES, format="json")
    ).status_code == 200
    lucia = people["Lucía"]
    interview = ask(acme, lucia).json()
    token = portal_token("lucia@example.com")
    assert book(token, interview["id"], free(token, interview["id"])[0]).status_code == 200
    with tenant_context(acme.company.id):
        start = timezone.now() - timedelta(hours=2)
        Interview.objects.filter(pk=interview["id"]).update(
            starts_at=start, ends_at=start + timedelta(hours=1)
        )
        PanelSeat.objects.filter(interview_id=interview["id"]).update(
            starts_at=start, ends_at=start + timedelta(hours=1)
        )
    assert send(acme.client("interviewer"), interview, score=4).status_code == 200
    assert send(recruiter, interview, score=2, recommendation="no").status_code == 200

    shared(acme, job, people)
    terna = acme.client("hiring_manager").get(url(job)).json()
    [first, _] = terna["finalists"]
    cards = first["scorecards"]
    assert cards["sent"] == 2
    api = next(c for c in cards["competencies"] if c["name"] == "Diseño de APIs")
    assert (api["average"], api["low"], api["high"], api["n"]) == (3.0, 2, 4, 2)

    for finalist in terna["finalists"]:
        for competency in finalist["scorecards"]["competencies"]:
            assert len(competency["ratings"]) == competency["n"]
            assert all(r["justification"].strip() for r in competency["ratings"])
        screening = finalist["screening"]
        assert screening["status"] == "ready"
        for requirement in screening["requirements"]:
            if requirement["verdict"] in ("meets", "partial"):
                assert requirement["evidence"] or requirement["override"]["reason"]


def test_an_interviewer_who_owes_a_scorecard_reads_none_in_the_terna(acme, job, people, hours):
    """Independence holds here too: the recruiter on the panel, before sending theirs."""
    recruiter = acme.client("recruiter")
    recruiter.put(f"/api/jobs/{job['id']}/competencies/", COMPETENCIES, format="json")
    interview = ask(acme, people["Lucía"]).json()
    token = portal_token("lucia@example.com")
    book(token, interview["id"], free(token, interview["id"])[0])
    with tenant_context(acme.company.id):
        start = timezone.now() - timedelta(hours=2)
        Interview.objects.filter(pk=interview["id"]).update(
            starts_at=start, ends_at=start + timedelta(hours=1)
        )
        PanelSeat.objects.filter(interview_id=interview["id"]).update(
            starts_at=start, ends_at=start + timedelta(hours=1)
        )
    send(acme.client("interviewer"), interview)
    shared(acme, job, people)
    mine = recruiter.get(url(job)).json()["finalists"][0]["scorecards"]
    assert mine == {"owed": True, "sent": 0, "recommendations": [], "competencies": []}


def test_deciding_closes_everyone_else_explicitly(acme, job, people, deliver):
    shared(acme, job, people)
    manager = acme.client("hiring_manager")
    proposal = closing(manager, job)
    named = {p["candidate"]: p for p in proposal["people"]}
    assert set(named) == {"Lucía Torres", "Mario Ruiz", "Ana Gómez", "Iván Soto"}
    assert named["Mario Ruiz"]["finalist"]
    assert not named["Ana Gómez"]["finalist"]
    [draft] = proposal["drafts"]
    assert draft["language"] == "es"
    assert "{{ candidate.first_name }}" in draft["body"]

    lucia, mario, ana, ivan = (people[n]["id"] for n in ("Lucía", "Mario", "Ana", "Iván"))
    tomorrow = timezone.now() + timedelta(days=1)
    decision = {
        "chosen": lucia,
        "reason": "La más sólida en diseño de APIs.",
        "send": [mario, ana],
        "skip": [],
        "drafts": [draft],
        "scheduled_for": tomorrow.isoformat(),
    }
    # Nobody is left out silently: Iván must get the email or be marked without it.
    incomplete = manager.post(url(job, "decide/"), decision, format="json")
    assert incomplete.status_code == 400
    assert incomplete.json()["applications"] == [str(ivan)]
    both = manager.post(url(job, "decide/"), {**decision, "skip": [ana]}, format="json")
    assert both.status_code == 400
    assert both.json()["applications"] == [str(ana)]
    no_reason = manager.post(
        url(job, "decide/"), {**decision, "skip": [ivan], "reason": " "}, format="json"
    )
    assert no_reason.status_code == 400

    decided = manager.post(url(job, "decide/"), {**decision, "skip": [ivan]}, format="json")
    assert decided.status_code == 200, decided.json()
    terna = decided.json()
    assert terna["status"] == "decided"
    assert not terna["can_decide"]
    assert terna["decision"]["chosen"] == lucia
    assert terna["decision"]["decided_by_name"] == acme.people["hiring_manager"].full_name
    assert (terna["decision"]["sent"], terna["decision"]["skipped"]) == (2, 1)

    with tenant_context(acme.company.id):
        stages = dict(Application.objects.values_list("id", "stage__kind"))
        reasons = dict(Application.objects.values_list("id", "rejection_reason"))
        emails = list(EmailMessage.objects.filter(kind="rejection").order_by("to"))
        event = OutboxEvent.objects.get(type=EventType.SHORTLIST_DECIDED)
    assert stages == {lucia: "hired", mario: "rejected", ana: "rejected", ivan: "rejected"}
    assert {reasons[pk] for pk in (mario, ana, ivan)} == {"other_candidate"}
    assert [e.to for e in emails] == ["ana@example.com", "mario@example.com"]
    assert "Mario" in emails[1].body
    assert "{{" not in emails[1].body
    assert all(e.scheduled_for == tomorrow for e in emails)
    assert event.payload["sent"] == 2
    assert event.payload["skipped"] == 1

    # Decided is decided: no second decision, no new finalists.
    again = manager.post(url(job, "decide/"), {**decision, "skip": [ivan]}, format="json")
    assert again.status_code == 409
    assert put(acme.client("recruiter"), job, people["Mario"]).status_code == 409


def test_only_the_jobs_hiring_manager_or_the_recruiters_decide(acme, job, people):
    shared(acme, job, people)
    assert acme.client("interviewer").get(url(job, "closing/")).status_code == 403
    chooser = {"chosen": people["Ana"]["id"], "reason": "x", "skip": [], "send": []}
    # Ana applied, but isn't a finalist.
    refused = acme.client("recruiter").post(url(job, "decide/"), chooser, format="json")
    assert refused.status_code == 400
    assert refused.json()["code"] == "not_a_finalist"
