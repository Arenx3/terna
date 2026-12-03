"""Retention: what's due is announced, then purged, leaving nothing about the person
in storage or in any table, and the same figures in analytics."""

import uuid
from datetime import timedelta

import pytest
from dateutil.relativedelta import relativedelta
from django.apps import apps
from django.db import connection, models
from django.db.utils import InternalError, ProgrammingError
from django.utils import timezone

from analytics import metrics, projection
from analytics.models import ApplicationFact, QuestionAsk, StageVisit
from answers.models import Answer, AnswerRequest, Clip, Transcript, TranscriptSegment
from candidates import pipeline
from candidates.models import Application, Notification
from candidates.tests.conftest import Visitor
from conftest import TEST_BUCKET
from core.storage import s3_client
from demo.resumes import resume_pdf
from events.models import AuditEvent, EventType
from interviews.models import Interview, PanelSeat
from jobs.models import Question
from privacy import redaction, retention
from privacy.models import PurgedApplication
from scorecards.models import Scorecard
from shortlists import services as shortlists
from shortlists.models import Shortlist
from tenancy.context import tenant_context

pytestmark = pytest.mark.django_db

LUCIA = ("Lucía Torres", "lucia.torres@example.com", "+52 81 5555 0101")
MARIO = ("Mario Ruiz", "mario@example.com", "+52 55 1234 9876")
# What must be gone from everywhere once Lucía is purged.
TRACES = ("Lucía", "Lucia", "lucia.torres", "5555 0101")


def apply(acme, job, person):
    name, email, phone = person
    visitor = Visitor(acme, job)
    response = visitor.apply(
        visitor.upload(
            resume_pdf(
                [
                    name,
                    f"Backend Engineer · {email} · {phone}",
                    "# Experience",
                    "Senior Backend Engineer, Logística Norte (Jan 2019 – Present)",
                    "• Python and FastAPI services; REST APIs for 2M customers.",
                ]
            )
        ),
        {"HTTP_ACCEPT_LANGUAGE": "es"},
        full_name=name,
        email=email,
        phone=phone,
    )
    assert response.status_code == 202, response.json()


def bucket_keys() -> set[str]:
    client = s3_client()
    keys = set()
    for page in client.get_paginator("list_objects_v2").paginate(Bucket=TEST_BUCKET):
        keys |= {item["Key"] for item in page.get("Contents", [])}
    return keys


def put(key: str, body: bytes = b"x") -> None:
    s3_client().put_object(Bucket=TEST_BUCKET, Key=key, Body=body)


@pytest.fixture
def history(acme, open_job, instant, deliver):
    """Lucía, with everything Terna can hold about someone; Mario, who stays."""
    apply(acme, open_job, LUCIA)
    apply(acme, open_job, MARIO)
    deliver()
    recruiter = acme.client("recruiter")
    rows = {
        r["candidate"]["full_name"].split()[0]: r
        for r in recruiter.get(f"/api/jobs/{open_job['id']}/applications/").json()
    }
    lucia = rows["Lucía"]
    recruiter.post(
        f"/api/applications/{lucia['id']}/comments/",
        {"body": "Lucía habló muy bien de su equipo en Logística Norte."},
        format="json",
    )
    recruiter.post(
        f"/api/applications/{lucia['id']}/emails/",
        {"kind": "rejection", "subject": "Hola Lucía", "body": "Lucía, gracias por tu tiempo."},
        format="json",
    )
    with tenant_context(acme.company.id):
        application = Application.objects.get(pk=lucia["id"])
        job = application.job
        question = Question.objects.create(
            job=job, text="¿Por qué nosotros?", formats=["video"], position=0
        )
        recording = f"answers/{acme.company.id}/{uuid.uuid4()}.webm"
        for key in (
            recording,
            recording[:-5] + "/hls/master.m3u8",
            recording[:-5] + "/thumbnail.jpg",
        ):
            put(key)
        request = AnswerRequest.objects.create(
            application=application, token_hash="b" * 64, expires_at=timezone.now()
        )
        answer = Answer.objects.create(
            request=request,
            question=question,
            question_text=question.text,
            format="video",
            storage_key=recording,
            media_status="ready",
            duration_seconds=30,
        )
        transcript = Transcript.objects.create(
            answer=answer, storage_key=recording, status="ready", text="Soy Lucía Torres."
        )
        TranscriptSegment.objects.create(
            transcript=transcript,
            position=0,
            start=0,
            end=2,
            text="Soy Lucía Torres.",
            redacted="Soy [nombre].",
            confidence=0.9,
        )
        Clip.objects.create(
            answer=answer,
            storage_key=recording,
            start=0,
            end=2,
            created_by=acme.people["recruiter"],
            created_by_name="Recruiter Acme",
            expires_at=timezone.now() + timedelta(days=7),
        )
        start = timezone.now() - timedelta(days=2)
        interview = Interview.objects.create(
            application=application,
            title="Técnica con Lucía",
            duration_minutes=60,
            mode="video",
            window_starts_at=start,
            window_ends_at=start + timedelta(days=1),
            status="scheduled",
            starts_at=start,
            ends_at=start + timedelta(hours=1),
        )
        PanelSeat.objects.create(
            interview=interview,
            user=acme.people["interviewer"],
            starts_at=start,
            ends_at=start + timedelta(hours=1),
        )
        Scorecard.objects.create(
            interview=interview,
            interviewer=acme.people["interviewer"],
            interviewer_name="Interviewer Acme",
            status="submitted",
            recommendation="no",
            ratings=[{"competency": 1, "name": "APIs", "score": 2, "justification": "Lucía dudó."}],
        )
        shortlists.set_finalists(
            job, [{"application": lucia["id"], "note": "Lucía, segunda opción", "clips": []}]
        )
        Shortlist.objects.update(reason="Lucía Torres no tenía Kubernetes.")
        # Out of the process, thirteen months ago.
        pipeline.move(
            application.pk,
            job.stages.get(kind="rejected"),
            expected_stage_id=application.stage_id,
            reason="requirements",
        )
    deliver()
    with tenant_context(acme.company.id):
        Application.objects.filter(pk=lucia["id"]).update(
            stage_entered_at=timezone.now() - relativedelta(months=13)
        )
        resume_key = Application.objects.get(pk=lucia["id"]).resume.storage_key
    return {
        "lucia": lucia,
        "mario": rows["Mario"],
        "keys": {resume_key, recording},
        "prefix": recording[:-5] + "/",
    }


def traces() -> list[str]:
    """Every table and text column still holding something of Lucía's."""
    found = []
    with connection.cursor() as cursor:
        for model in apps.get_models():
            columns = [
                f.column
                for f in model._meta.concrete_fields
                if isinstance(f, (models.CharField, models.TextField, models.JSONField))
            ]
            for column in columns:
                for trace in TRACES:
                    cursor.execute(
                        f'SELECT count(*) FROM "{model._meta.db_table}" '  # noqa: S608 (model names)
                        f'WHERE "{column}"::text ILIKE %s',
                        [f"%{trace}%"],
                    )
                    if cursor.fetchone()[0]:
                        found.append(f"{model._meta.db_table}.{column} ~ {trace}")
    return found


def figures():
    """Every figure analytics show, over a period that takes in everything."""
    now = timezone.now()
    data = metrics.figures(
        metrics.Scope(
            facts=ApplicationFact.objects.all(),
            visits=StageVisit.objects.all(),
            asks=QuestionAsk.objects.all(),
            since=now - timedelta(days=800),
            until=now,
        )
    )
    data.pop("period")
    return data


def test_a_purge_leaves_nothing_of_the_person_and_the_same_figures(acme, history, deliver):
    lucia = history["lucia"]["id"]
    with tenant_context(acme.company.id):
        assert traces()  # all of it is there before
        before = figures()
        assert history["keys"] <= bucket_keys()

        now = timezone.now()
        # Nothing goes before the admins are told, a week ahead.
        assert retention.purge(now) == 0
        assert retention.announce(now) == 1
        assert retention.announce(now) == 0  # once
        assert retention.purge(now + timedelta(days=6)) == 0
        assert retention.purge(now + timedelta(days=7, minutes=1)) == 1

        assert not Application.objects.filter(pk=lucia).exists()
        assert Application.objects.filter(pk=history["mario"]["id"]).exists()
        left = traces()
        after = figures()
        [ledger] = PurgedApplication.objects.all()
    assert left == []
    keys = bucket_keys()
    assert not history["keys"] & keys
    assert not [key for key in keys if key.startswith(history["prefix"])]
    assert after == before
    assert (ledger.application_id, ledger.reason) == (lucia, "closed")

    deliver()
    with tenant_context(acme.company.id):
        purged_event = AuditEvent.objects.get(type=EventType.PRIVACY_PURGED)
        told = Notification.objects.filter(kind="purge_scheduled").count()
        # Rebuilding analytics from the log keeps the purged record and the figures.
        projection.rebuild()
        rebuilt = figures()
    assert purged_event.payload["count"] == 1
    assert "Lucía" not in str(purged_event.payload)
    assert told == 0  # Lucía's application held the notification; it went with her
    assert rebuilt == before


def test_an_interrupted_purge_is_retried_without_orphans(acme, history, monkeypatch):
    lucia = history["lucia"]["id"]
    now = timezone.now()
    with tenant_context(acme.company.id):
        retention.announce(now)
        later = now + timedelta(days=8)

        # Storage fails halfway: the rows still name every object.
        real_delete = retention._delete_objects

        def halfway(keys, prefixes):
            real_delete(keys[:1], [])
            raise ConnectionError("storage went away")

        monkeypatch.setattr(retention, "_delete_objects", halfway)
        assert retention.purge(later) == 0
        assert Application.objects.filter(pk=lucia).exists()

        # Then the database fails after storage is cleared: rolled back, still named.
        monkeypatch.setattr(retention, "_delete_objects", real_delete)

        def broken(application_id):
            raise RuntimeError("database went away")

        monkeypatch.setattr(redaction, "redact_events", broken)
        assert retention.purge(later) == 0
        assert Application.objects.filter(pk=lucia).exists()
        assert retention.storage_keys(Application.objects.get(pk=lucia))[0]

        monkeypatch.undo()
        assert retention.purge(later) == 1
        left = traces()
    keys = bucket_keys()
    assert not history["keys"] & keys
    assert not [key for key in keys if key.startswith(history["prefix"])]
    assert left == []


def test_a_legal_hold_keeps_an_application_until_released(acme, history):
    lucia = history["lucia"]["id"]
    recruiter = acme.client("recruiter")
    assert acme.client("interviewer").post(
        f"/api/applications/{lucia}/hold/", {"reason": "x"}, format="json"
    ).status_code in (403, 404)
    held = recruiter.post(
        f"/api/applications/{lucia}/hold/",
        {"reason": "Demanda laboral en curso, expediente 123/2026."},
        format="json",
    )
    assert held.status_code == 200
    assert held.json()["held_by_name"] == acme.people["recruiter"].full_name
    now = timezone.now()
    with tenant_context(acme.company.id):
        assert retention.announce(now) == 0
        assert retention.purge(now + timedelta(days=30)) == 0
    settings = acme.client("admin").get("/api/privacy/").json()
    assert [h["application"] for h in settings["held"]] == [lucia]
    assert settings["held"][0]["purge_on"] is None

    assert recruiter.delete(f"/api/applications/{lucia}/hold/").status_code == 200
    with tenant_context(acme.company.id):
        assert retention.announce(now) == 1  # announced again before any purge


def test_admins_set_the_policy_and_see_what_is_coming(acme, history):
    admin = acme.client("admin")
    assert acme.client("recruiter").get("/api/privacy/").status_code == 403
    page = admin.get("/api/privacy/").json()
    assert page["policy"] == {"closed_months": 12, "hired_months": 0, "notice_days": 7}
    [coming] = page["upcoming"]
    assert coming["candidate"] == "Lucía Torres"
    assert coming["outcome"] == "closed"
    # Two years for those not chosen: nothing is due any more.
    saved = admin.put(
        "/api/privacy/", {"closed_months": 24, "hired_months": 36, "notice_days": 14}, format="json"
    )
    assert saved.status_code == 200
    assert saved.json()["upcoming"] == []
    bad = admin.put(
        "/api/privacy/", {"closed_months": 0, "hired_months": 0, "notice_days": 7}, format="json"
    )
    assert bad.status_code == 400


def test_the_privacy_notice_is_the_companys_and_versioned(acme, globex, open_job, instant):
    public = f"/api/careers/{acme.company.slug}"
    default = acme.client("admin").get("/api/privacy/").json()["notice"]
    assert default["custom"] is False
    visitor = Visitor(acme, open_job)
    assert visitor.client.get(f"{public}/privacy/").json()["version"] == default["version"]

    admin = acme.client("admin")
    assert (
        acme.client("recruiter")
        .post("/api/privacy/notice/", {"body_es": "x"}, format="json")
        .status_code
        == 403
    )
    published = admin.post(
        "/api/privacy/notice/",
        {"body_es": "## Quiénes somos\nAcme trata tus datos para reclutar.", "body_en": ""},
        format="json",
    )
    assert published.status_code == 201
    assert published.json()["version"] == "v1"
    notice = visitor.client.get(f"{public}/privacy/").json()
    assert notice["custom"] is True
    assert notice["body_es"].startswith("## Quiénes somos")
    assert "published_by_name" not in notice
    # Another company still has Terna's.
    other = Visitor(globex, open_job).client.get(f"/api/careers/{globex.company.slug}/privacy/")
    assert other.json()["custom"] is False

    # Applying with the notice read before it changed: asked to read the new one.
    form = visitor.client.get(f"{visitor.base}/apply/").json()
    assert form["privacy_notice_version"] == "v1"
    stale = visitor.apply(
        visitor.upload(resume_pdf(["Ana Pérez"])), notice_version=default["version"]
    )
    assert stale.status_code == 400
    assert stale.json()["notice_version"]
    fresh = visitor.apply(visitor.upload(resume_pdf(["Ana Pérez"])), notice_version="v1")
    assert fresh.status_code == 202
    with tenant_context(acme.company.id):
        from candidates.models import ConsentRecord

        assert ConsentRecord.objects.get().notice_version == "v1"


def test_the_audit_log_takes_a_redaction_and_nothing_else(acme, history):
    with tenant_context(acme.company.id):
        event = AuditEvent.objects.filter(entity_type="application").first()
        refused = (InternalError, ProgrammingError)
        with connection.cursor() as cursor:
            cursor.execute("SAVEPOINT before")
            with pytest.raises(refused):
                cursor.execute(
                    "UPDATE events_auditevent SET entity_label = '' WHERE id = %s", [event.id]
                )
            cursor.execute("ROLLBACK TO SAVEPOINT before")
            # Even redacting, an event's facts don't change.
            cursor.execute("SELECT set_config('app.redacting', 'on', true)")
            with pytest.raises(refused):
                cursor.execute(
                    "UPDATE events_auditevent SET type = 'job.created' WHERE id = %s", [event.id]
                )
            cursor.execute("ROLLBACK TO SAVEPOINT before")
            with pytest.raises(refused):
                cursor.execute("DELETE FROM events_auditevent WHERE id = %s", [event.id])
            cursor.execute("ROLLBACK TO SAVEPOINT before")
        assert redaction.redact_events(history["lucia"]["id"]) >= 3
        redacted = AuditEvent.objects.get(pk=event.pk)
    assert redacted.entity_label == ""
    assert redacted.payload["purged"] is True
    assert redacted.type == event.type
