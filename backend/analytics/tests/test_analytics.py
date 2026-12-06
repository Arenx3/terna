"""Analytics: tables a worker keeps from the events, and figures that add up."""

from datetime import timedelta
from itertools import count

import pytest
from django.utils import timezone

from analytics import alerts, metrics, projection
from analytics.models import ApplicationFact, QuestionAsk, StageVisit
from answers.models import Answer, AnswerRequest
from candidates import services as candidate_services
from candidates.models import Application, Candidate, Notification
from candidates.tests.conftest import PDF, Visitor
from events.models import EventType
from jobs.models import Job, PipelineStage, Question
from tenancy.context import tenant_context
from tenancy.models import Company

pytestmark = pytest.mark.django_db

DAY = timedelta(days=1)
ids = count(10_000_000)


def happened(type_, application, at, *, actor=True, **payload):
    projection.apply(
        projection.Happened(
            id=next(ids),
            type=type_,
            entity_id=str(application.id),
            actor_id="00000000-0000-0000-0000-000000000001" if actor else None,
            payload=payload,
            occurred_at=at,
        )
    )


def stage(job, kind) -> dict:
    row = PipelineStage.objects.get(job=job, kind=kind)
    return {"id": row.id, "kind": row.kind, "name": row.name}


def submitted(job, name, at, source):
    candidate = Candidate.objects.create(full_name=name, email=f"{name.lower()}@example.com")
    application = Application.objects.create(
        job=job, candidate=candidate, stage=job.stages.order_by("position").first(), source=source
    )
    happened(
        EventType.APPLICATION_SUBMITTED,
        application,
        at,
        actor=False,
        job_id=str(job.id),
        source=source,
        stage=stage(job, "applied"),
    )
    return application


def moves(job, application, *steps):
    """Each step: (kind, when). Moved by someone on the team."""
    current = "applied"
    for kind, at in steps:
        happened(
            EventType.APPLICATION_STAGE_CHANGED,
            application,
            at,
            job_id=str(job.id),
            **{"from": stage(job, current), "to": stage(job, kind)},
        )
        current = kind


@pytest.fixture
def known(acme, open_job):
    """Four applications with a history worked out by hand (see the test)."""
    start = timezone.now() - 20 * DAY
    with tenant_context(acme.company.id):
        job = Job.objects.get(pk=open_job["id"])
        q1 = Question.objects.create(job=job, text="Why us?", formats=["text", "video"], position=0)
        q2 = Question.objects.create(job=job, text="A project", formats=["video"], position=1)
        a1 = submitted(job, "Uno", start, "linkedin")
        a2 = submitted(job, "Dos", start, "careers")
        a3 = submitted(job, "Tres", start + DAY, "linkedin")
        a4 = submitted(job, "Cuatro", start + 2 * DAY, "careers")
        moves(
            job,
            a1,
            ("screening", start + DAY),
            ("interview", start + 3 * DAY),
            ("offer", start + 6 * DAY),
            ("hired", start + 10 * DAY),
        )
        moves(
            job,
            a2,
            ("screening", start + 2 * DAY),
            ("interview", start + 5 * DAY),
            ("rejected", start + 7 * DAY),
        )
        moves(job, a3, ("screening", start + 2 * DAY), ("rejected", start + 4 * DAY))
        for application in (a1, a2):
            happened(EventType.ANSWERS_INVITED, application, start + 3 * DAY, job_id=str(job.id))
        request = AnswerRequest.objects.create(
            application=a1, token_hash="a" * 64, expires_at=start + 10 * DAY
        )
        Answer.objects.create(request=request, question=q1, question_text=q1.text, format="text")
        Answer.objects.create(request=request, question=q2, question_text=q2.text, format="video")
        happened(EventType.ANSWERS_SUBMITTED, a1, start + 4 * DAY, actor=False, answers=2)
    return {"job": job, "a1": a1, "a2": a2, "a3": a3, "a4": a4, "start": start}


def test_the_figures_add_up_for_a_known_history(acme, known):
    """Worked out by hand:
    - Uno (LinkedIn): applied d0, screening d1, interview d3, offer d6, hired d10.
    - Dos (careers): applied d0, screening d2, interview d5, rejected d7.
    - Tres (LinkedIn): applied d1, screening d2, rejected d4.
    - Cuatro (careers): applied d2, still there.
    Questions: Q1 in text or video, Q2 in video; Uno and Dos were asked both, Uno
    answered Q1 in text and Q2 in video, Dos never answered.
    """
    with tenant_context(acme.company.id):
        now = timezone.now()
        data = metrics.figures(
            metrics.Scope(
                facts=ApplicationFact.objects.all(),
                visits=StageVisit.objects.all(),
                asks=QuestionAsk.objects.all(),
                since=now - 30 * DAY,
                until=now,
            )
        )
    assert data["applications"] == 4
    assert data["hires"] == 1
    assert data["time_to_hire"] == {"n": 1, "median_days": 10.0, "p75_days": 10.0}
    assert [(s["kind"], s["reached"], s["conversion"]) for s in data["funnel"]] == [
        ("applied", 4, None),
        ("screening", 3, 0.75),
        ("interview", 2, 0.667),
        ("offer", 1, 0.5),
        ("hired", 1, 1.0),
    ]
    # Percentiles interpolate, like PERCENTILE.INC: [1, 1, 2] -> median 1, p75 1.5.
    assert [(s["kind"], s["n"], s["median_days"], s["p75_days"]) for s in data["stages"]] == [
        ("applied", 3, 1.0, 1.5),
        ("screening", 3, 2.0, 2.5),
        ("interview", 2, 2.5, 2.8),  # 2.75 days, shown to one decimal
        ("offer", 1, 4.0, 4.0),
    ]
    assert data["sources"] == [
        {"source": "careers", "applications": 2, "interviews": 1, "hires": 0},
        {"source": "linkedin", "applications": 2, "interviews": 1, "hires": 1},
    ]
    assert data["formats"] == [
        {"format": "text", "offered": 2, "answered": 1, "chosen": 1},
        {"format": "audio", "offered": 0, "answered": 0, "chosen": 0},
        {"format": "video", "offered": 4, "answered": 2, "chosen": 1},
    ]


def test_the_api_serves_the_same_figures_by_period_and_job(acme, globex, known):
    recruiter = acme.client("recruiter")
    page = recruiter.get("/api/analytics/?days=30").json()
    assert page["applications"] == 4
    assert page["period"]["days"] == 30
    assert page["funnel"][1]["reached"] == 3
    one = recruiter.get(f"/api/analytics/?days=30&job={known['job'].id}").json()
    assert one["job"] == str(known["job"].id)
    assert one["sources"] == page["sources"]
    # Older than the period: nothing counted.
    with tenant_context(acme.company.id):
        ApplicationFact.objects.update(submitted_at=timezone.now() - 100 * DAY)
    assert recruiter.get("/api/analytics/?days=90").json()["applications"] == 0
    assert recruiter.get("/api/analytics/?days=365").json()["applications"] == 4
    assert recruiter.get("/api/analytics/?days=7").status_code == 400

    # Another company sees none of it, and can't ask for its job.
    other = globex.client("admin")
    theirs = other.get("/api/analytics/?days=365").json()
    assert theirs["applications"] == 0
    assert theirs["sources"] == []
    assert other.get(f"/api/analytics/?days=30&job={known['job'].id}").status_code == 404
    # Interviewers don't read analytics.
    assert acme.client("interviewer").get("/api/analytics/").status_code == 403


def test_a_hiring_manager_sees_only_their_jobs(acme, known):
    manager = acme.client("hiring_manager")
    assert manager.get("/api/analytics/?days=30").json()["applications"] == 0
    assert manager.get(f"/api/analytics/?days=30&job={known['job'].id}").status_code == 404
    with tenant_context(acme.company.id):
        Job.objects.filter(pk=known["job"].id).update(hiring_manager=acme.people["hiring_manager"])
    assert manager.get("/api/analytics/?days=30").json()["applications"] == 4


def test_candidates_waiting_on_the_team_are_flagged_once(acme, known, deliver):
    """Cuatro applied 18 days ago and nobody answered; the rest are hired or out."""
    recruiter = acme.client("recruiter")
    waiting = recruiter.get("/api/analytics/?days=30").json()["waiting"]
    assert waiting["days"] == 5
    assert [w["candidate"] for w in waiting["items"]] == ["Cuatro"]
    assert waiting["count"] == 1
    assert not waiting["can_configure"]

    with tenant_context(acme.company.id):
        assert alerts.alert() == 1
        assert alerts.alert() == 0  # once per wait
    deliver()
    with tenant_context(acme.company.id):
        told = set(
            Notification.objects.filter(kind="awaiting_response").values_list(
                "recipient__email", flat=True
            )
        )
    assert told == {"admin@acme.test", "recruiter@acme.test"}

    # Someone writes to Cuatro: no longer waiting.
    with tenant_context(acme.company.id):
        happened(EventType.EMAIL_QUEUED, known["a4"], timezone.now(), kind="custom")
    assert recruiter.get("/api/analytics/?days=30").json()["waiting"]["count"] == 0


def test_only_admins_change_how_long_a_candidate_may_wait(acme, known):
    assert (
        acme.client("recruiter").put("/api/analytics/alerts/", {"days": 2}, format="json")
    ).status_code == 403
    admin = acme.client("admin")
    assert admin.get("/api/analytics/?days=30").json()["waiting"]["can_configure"]
    saved = admin.put("/api/analytics/alerts/", {"days": 30}, format="json")
    assert saved.json() == {"days": 30}
    assert admin.get("/api/analytics/?days=30").json()["waiting"]["count"] == 0
    admin.put("/api/analytics/alerts/", {"days": 0}, format="json")
    with tenant_context(acme.company.id):
        assert Company.objects.get().response_alert_days == 0
        assert alerts.alert() == 0  # off


def test_the_worker_keeps_the_tables_from_real_events(acme, open_job, instant, deliver):
    """Through the API and the outbox: applying from a tagged link, then moving on."""
    visitor = Visitor(acme, open_job)
    applied = visitor.apply(visitor.upload(PDF), {"HTTP_ACCEPT_LANGUAGE": "es"}, source="LinkedIn")
    assert applied.status_code == 202
    deliver()
    recruiter = acme.client("recruiter")
    [row] = recruiter.get(f"/api/jobs/{open_job['id']}/applications/").json()
    stages = {
        s["kind"]: s["id"] for s in recruiter.get(f"/api/jobs/{open_job['id']}/").json()["stages"]
    }
    moved = recruiter.post(
        f"/api/applications/{row['id']}/move/",
        {"stage": stages["interview"], "from_stage": row["stage"]["id"]},
        format="json",
    )
    assert moved.status_code == 200, moved.json()
    deliver()
    with tenant_context(acme.company.id):
        fact = ApplicationFact.objects.get(pk=row["id"])
        visits = list(StageVisit.objects.filter(application_id=row["id"]).order_by("entered_at"))
        live = list(ApplicationFact.objects.values("pk", "source", "furthest", "submitted_at"))
        # Thrown away and replayed from the audit log: the same tables.
        assert projection.rebuild() >= 2
        replayed = list(ApplicationFact.objects.values("pk", "source", "furthest", "submitted_at"))
    assert fact.source == "linkedin"
    assert fact.furthest == 2
    assert fact.last_team_at is not None
    assert [(v.kind, v.left_at is not None) for v in visits] == [
        ("applied", True),
        ("interview", False),
    ]
    assert replayed == live


@pytest.mark.parametrize(
    ("tag", "source"),
    [
        ("", "careers"),
        ("LinkedIn", "linkedin"),
        ("lnkd.in", "linkedin"),
        ("OCC.com.mx", "occ"),
        ("referido", "referral"),
        ("<script>", "other"),
    ],
)
def test_a_link_tag_becomes_one_of_the_known_sources(tag, source):
    assert candidate_services.source_of(tag) == source


def test_delivering_an_event_twice_counts_it_once(acme, known):
    with tenant_context(acme.company.id):
        before = StageVisit.objects.count()
        a4, job = known["a4"], known["job"]
        move = projection.Happened(
            id=next(ids),
            type=EventType.APPLICATION_STAGE_CHANGED,
            entity_id=str(a4.id),
            actor_id="00000000-0000-0000-0000-000000000001",
            payload={"from": stage(job, "applied"), "to": stage(job, "screening")},
            occurred_at=timezone.now(),
        )
        projection.apply(move)
        projection.apply(move)
        assert StageVisit.objects.count() == before + 1
        assert StageVisit.objects.filter(application=a4, left_at__isnull=True).count() == 1
        assert ApplicationFact.objects.get(pk=a4.pk).furthest == 1


def test_a_move_delivered_before_its_application_waits_for_it(acme, open_job):
    """Two dispatchers can take one company's events in parallel batches: a move can
    arrive before the application it's about. It waits (stays pending) and counts."""
    with tenant_context(acme.company.id):
        job = Job.objects.get(pk=open_job["id"])
        candidate = Candidate.objects.create(full_name="Siete", email="siete@example.com")
        application = Application.objects.create(
            job=job, candidate=candidate, stage=job.stages.order_by("position").first()
        )
        at = timezone.now() - 3 * DAY
        submitted = projection.Happened(
            id=next(ids),
            type=EventType.APPLICATION_SUBMITTED,
            entity_id=str(application.id),
            actor_id=None,
            payload={"job_id": str(job.id), "stage": stage(job, "applied")},
            occurred_at=at,
        )
        moved = projection.Happened(
            id=next(ids),
            type=EventType.APPLICATION_STAGE_CHANGED,
            entity_id=str(application.id),
            actor_id="00000000-0000-0000-0000-000000000001",
            payload={"from": stage(job, "applied"), "to": stage(job, "rejected")},
            occurred_at=at + DAY,
        )
        with pytest.raises(projection.NotYet):
            projection.apply(moved)
        projection.apply(submitted)
        projection.apply(moved)
        fact = ApplicationFact.objects.get(pk=application.pk)
    assert fact.rejected_at == at + DAY
