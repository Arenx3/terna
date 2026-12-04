"""Data requests (ARCO, GDPR): asked from the portal, confirmed by email, answered
by the admins on time; exports hold everything and nothing else; erasure leaves
nothing behind."""

import io
import json
import re
import uuid
import zipfile
from datetime import date, datetime, timedelta

import pytest
from django.contrib.postgres.search import SearchVector
from django.core import mail
from django.utils import timezone

from answers.models import Answer, AnswerRequest, Clip, Transcript, TranscriptSegment
from candidates.models import Application, Candidate, Notification
from candidates.tests.conftest import Visitor
from conftest import TEST_BUCKET
from core.storage import s3_client
from demo.resumes import resume_pdf
from events.models import AuditEvent, EventType
from interviews.tests.test_interviews import portal_token
from jobs.models import Question
from privacy import requests
from privacy.models import DataRequest
from privacy.tests.test_retention import bucket_keys, put, traces
from tenancy.context import tenant_context

pytestmark = pytest.mark.django_db

EMAIL = "lucia.torres@example.com"


def apply(team, job, title_line: str, email: str = EMAIL):
    visitor = Visitor(team, job)
    response = visitor.apply(
        visitor.upload(resume_pdf(["Lucía Torres", f"{title_line} · {email}"])),
        {"HTTP_ACCEPT_LANGUAGE": "es"},
        full_name="Lucía Torres",
        email=email,
        phone="+52 81 5555 0101",
    )
    assert response.status_code == 202, response.json()


@pytest.fixture
def lucia(acme, open_job, instant, deliver):
    apply(acme, open_job, "Backend Engineer at Acme")
    deliver()
    with tenant_context(acme.company.id):
        application = Application.objects.get(candidate__email=EMAIL)
    return {"application": application, "portal": portal_token(EMAIL)}


def ask(client_token, kind="access", details="", capture=None):
    from rest_framework.test import APIClient

    client = APIClient()
    url = f"/api/portal/{client_token}/requests/"
    if capture is None:
        return client.post(url, {"kind": kind, "details": details}, format="json")
    with capture(execute=True):
        return client.post(url, {"kind": kind, "details": details}, format="json")


def confirm_link() -> str:
    [message] = [m for m in mail.outbox if "/data-requests/" in m.body][-1:]
    return re.search(r"/data-requests/(\S+)", message.body).group(1)


def confirmed(acme, lucia, kind, django_capture_on_commit_callbacks, details=""):
    from rest_framework.test import APIClient

    made = ask(lucia["portal"], kind, details, django_capture_on_commit_callbacks)
    assert made.status_code == 201, made.json()
    response = APIClient().post(f"/api/data-requests/confirm/{confirm_link()}/")
    assert response.status_code == 200, response.json()
    with tenant_context(acme.company.id):
        return DataRequest.objects.get(reference=made.json()["reference"])


def test_the_deadlines_follow_both_laws():
    # A Friday: twenty business days later is a Friday four weeks on.
    friday = timezone.make_aware(datetime(2026, 12, 4, 10))
    lfpdppp, gdpr = requests.deadlines(friday)
    assert lfpdppp == date(2027, 1, 1)
    assert gdpr == date(2027, 1, 4)


def test_a_request_is_asked_in_the_portal_and_counts_once_confirmed(
    acme, lucia, django_capture_on_commit_callbacks, deliver
):
    made = ask(lucia["portal"], "access", "Quiero mis datos.", django_capture_on_commit_callbacks)
    assert made.status_code == 201
    assert made.json()["status"] == "unconfirmed"
    admin = acme.client("admin")
    # Not in the inbox until the person confirms it from their email.
    assert admin.get("/api/privacy/requests/").json() == []

    from rest_framework.test import APIClient

    token = confirm_link()
    assert APIClient().post(f"/api/data-requests/confirm/{token}/").status_code == 200
    assert APIClient().post(f"/api/data-requests/confirm/{token[:-3]}abc/").status_code == 404
    [row] = admin.get("/api/privacy/requests/").json()
    assert row["status"] == "received"
    assert row["kind"] == "access"
    assert row["person"]["email"] == EMAIL
    assert row["due_on"] == min(row["lfpdppp_due"], row["gdpr_due"])
    assert 0 < row["days_left"] <= 31

    deliver()
    with tenant_context(acme.company.id):
        assert Notification.objects.filter(kind="data_request").count() == 1
        event = AuditEvent.objects.get(type=EventType.DATA_REQUEST_RECEIVED)
    assert event.entity_label == row["reference"]
    assert "Lucía" not in json.dumps(event.payload)
    portal = APIClient().get(f"/api/portal/{lucia['portal']}/requests/").json()
    assert [r["status"] for r in portal] == ["received"]
    # Only admins answer them.
    assert acme.client("recruiter").get("/api/privacy/requests/").status_code == 403


def test_an_export_holds_everything_of_that_company_and_nothing_of_another(
    acme, globex, open_job, lucia, job_payload, django_capture_on_commit_callbacks, deliver
):
    # The same person also applied to another company, with another résumé.
    other_job = globex.client("recruiter").post("/api/jobs/", job_payload(), format="json").json()
    globex.client("recruiter").post(f"/api/jobs/{other_job['id']}/publish/")
    with tenant_context(globex.company.id):
        from jobs.models import Job

        Job.objects.filter(pk=other_job["id"]).update(title="Globex Payroll Lead")
    apply(globex, other_job, "Payroll Lead at Globex")
    deliver()

    application = lucia["application"]
    acme.client("recruiter").post(
        f"/api/applications/{application.id}/comments/",
        {"body": "Muy clara al explicar su arquitectura."},
        format="json",
    )
    recording = f"answers/{acme.company.id}/{uuid.uuid4()}.webm"
    put(recording, b"recording bytes")
    with tenant_context(acme.company.id):
        question = Question.objects.create(
            job=application.job, text="¿Por qué nosotros?", formats=["video"], position=0
        )
        request_ = AnswerRequest.objects.create(
            application=application, token_hash="c" * 64, expires_at=timezone.now()
        )
        answer = Answer.objects.create(
            request=request_,
            question=question,
            question_text=question.text,
            format="video",
            storage_key=recording,
        )
        Transcript.objects.create(
            answer=answer,
            storage_key=recording,
            status="ready",
            text="Me gusta su producto de logística.",
        )

    data_request = confirmed(acme, lucia, "access", django_capture_on_commit_callbacks)
    admin = acme.client("admin")
    with django_capture_on_commit_callbacks(execute=True):
        resolved = admin.post(
            f"/api/privacy/requests/{data_request.pk}/resolve/", {}, format="json"
        )
    assert resolved.status_code == 200, resolved.json()
    row = admin.get(f"/api/privacy/requests/{data_request.pk}/").json()
    assert row["status"] == "resolved"
    assert row["export_url"]

    with tenant_context(acme.company.id):
        key = DataRequest.objects.get(pk=data_request.pk).export_key
    archive = zipfile.ZipFile(
        io.BytesIO(s3_client().get_object(Bucket=TEST_BUCKET, Key=key)["Body"].read())
    )
    names = set(archive.namelist())
    data = json.loads(archive.read("data.json"))
    text = archive.read("data.json").decode()
    assert {"README.txt", "data.json"} <= names
    assert data["person"]["email"] == EMAIL
    assert data["consents"][0]["privacy_notice"]
    [applied] = data["applications"]
    assert applied["job"]["title"] == application.job.title
    assert applied["notes"][0]["text"] == "Muy clara al explicar su arquitectura."
    assert applied["answers"][0]["transcript"] == "Me gusta su producto de logística."
    assert archive.read(applied["answers"][0]["recording"]) == b"recording bytes"
    assert applied["resume"] in names
    # Nothing of the other company: not its job, not its résumé.
    assert "Globex" not in text
    assert not any(b"Payroll Lead at Globex" in archive.read(name) for name in names)
    # The comment's author is a third party: not in the export.
    assert acme.people["recruiter"].full_name not in text

    # The person gets the link by email; it leads to storage, for a week.
    [sent] = [m for m in mail.outbox if "/api/data-requests/export/" in m.body]
    link = re.search(r"(/api/data-requests/export/\S+)", sent.body).group(1)
    from rest_framework.test import APIClient

    download = APIClient().get(link)
    assert download.status_code == 302
    assert key in download["Location"]


def test_erasure_leaves_nothing_in_search_board_clips_or_storage(
    acme, open_job, lucia, django_capture_on_commit_callbacks, deliver
):
    application = lucia["application"]
    recruiter = acme.client("recruiter")
    recording = f"answers/{acme.company.id}/{uuid.uuid4()}.webm"
    for key in (recording, recording[:-5] + "/hls/master.m3u8"):
        put(key)
    with tenant_context(acme.company.id):
        question = Question.objects.create(
            job=application.job, text="Cuéntanos de ti", formats=["video"], position=0
        )
        request_ = AnswerRequest.objects.create(
            application=application, token_hash="d" * 64, expires_at=timezone.now()
        )
        answer = Answer.objects.create(
            request=request_,
            question=question,
            question_text=question.text,
            format="video",
            storage_key=recording,
            media_status="ready",
            duration_seconds=10,
        )
        transcript = Transcript.objects.create(
            answer=answer, storage_key=recording, status="ready", text="Kubernetes en producción"
        )
        TranscriptSegment.objects.create(
            transcript=transcript,
            position=0,
            start=0,
            end=3,
            text="Kubernetes en producción",
            confidence=0.9,
        )
        TranscriptSegment.objects.update(search=SearchVector("text", config="simple"))
        clip = Clip.objects.create(
            answer=answer,
            storage_key=recording,
            start=0,
            end=3,
            created_by=acme.people["recruiter"],
            created_by_name="Recruiter Acme",
            expires_at=timezone.now() + timedelta(days=7),
        )
        from answers import clips

        clip_path = f"/api/clips/{clips.token(clip)}/"
        resume_key = application.resume.storage_key
    search = f"/api/jobs/{open_job['id']}/answers/search/?q=Kubernetes"
    assert recruiter.get(search).json()["results"]
    assert recruiter.get(clip_path).status_code == 200

    data_request = confirmed(acme, lucia, "cancellation", django_capture_on_commit_callbacks)
    with django_capture_on_commit_callbacks(execute=True):
        erased = acme.client("admin").post(
            f"/api/privacy/requests/{data_request.pk}/resolve/", {}, format="json"
        )
    assert erased.status_code == 200, erased.json()

    assert recruiter.get(search).json()["results"] == []
    assert recruiter.get(f"/api/jobs/{open_job['id']}/applications/").json() == []
    assert recruiter.get(clip_path).status_code == 404
    keys = bucket_keys()
    assert resume_key not in keys
    assert not [k for k in keys if k.startswith(recording[:-5])]
    with tenant_context(acme.company.id):
        assert not Candidate.objects.filter(email=EMAIL).exists()
        left = traces()
        kept = DataRequest.objects.get(pk=data_request.pk)
    assert left == []
    # What's kept of the request: that it was asked and answered, by whom, in time.
    assert (kept.status, kept.candidate_id, kept.details) == ("resolved", None, "")
    assert kept.received_at
    assert kept.resolved_at
    assert kept.due_on
    assert any("Atendimos tu solicitud" in m.subject for m in mail.outbox)


def test_a_legal_hold_is_the_answer_to_an_erasure(acme, lucia, django_capture_on_commit_callbacks):
    admin = acme.client("admin")
    application = lucia["application"]
    admin.post(
        f"/api/applications/{application.id}/hold/",
        {"reason": "Demanda laboral en curso."},
        format="json",
    )
    data_request = confirmed(acme, lucia, "cancellation", django_capture_on_commit_callbacks)
    refused = admin.post(f"/api/privacy/requests/{data_request.pk}/resolve/", {}, format="json")
    assert refused.status_code == 409
    assert refused.json()["code"] == "request_on_hold"
    with django_capture_on_commit_callbacks(execute=True):
        rejected = admin.post(
            f"/api/privacy/requests/{data_request.pk}/reject/",
            {"reason": "Tus datos se conservan por una demanda laboral en curso."},
            format="json",
        )
    assert rejected.json()["status"] == "rejected"
    assert any("Sobre tu solicitud" in m.subject for m in mail.outbox)
    again = admin.post(f"/api/privacy/requests/{data_request.pk}/start/")
    assert again.status_code == 409


def test_a_rectification_corrects_the_record(acme, lucia, django_capture_on_commit_callbacks):
    data_request = confirmed(
        acme,
        lucia,
        "rectification",
        django_capture_on_commit_callbacks,
        "Mi apellido es Torres Ruiz.",
    )
    admin = acme.client("admin")
    assert admin.post(f"/api/privacy/requests/{data_request.pk}/start/").json()["status"] == (
        "in_progress"
    )
    done = admin.post(
        f"/api/privacy/requests/{data_request.pk}/resolve/",
        {"changes": {"full_name": "Lucía Torres Ruiz"}, "note": "Corregimos tu apellido."},
        format="json",
    )
    assert done.json()["status"] == "resolved"
    with tenant_context(acme.company.id):
        assert Candidate.objects.get(email=EMAIL).full_name == "Lucía Torres Ruiz"


def test_admins_are_alerted_before_a_deadline_once(
    acme, lucia, django_capture_on_commit_callbacks, deliver
):
    data_request = confirmed(acme, lucia, "opposition", django_capture_on_commit_callbacks)
    with tenant_context(acme.company.id):
        assert requests.alert_due() == 0
        DataRequest.objects.filter(pk=data_request.pk).update(
            due_on=timezone.localdate() + timedelta(days=3)
        )
        assert requests.alert_due() == 1
        assert requests.alert_due() == 0
    deliver()
    with tenant_context(acme.company.id):
        told = Notification.objects.filter(kind="data_request_due")
        assert [n.recipient.email for n in told] == ["admin@acme.test"]


def test_another_company_sees_none_of_it(acme, globex, lucia, django_capture_on_commit_callbacks):
    data_request = confirmed(acme, lucia, "access", django_capture_on_commit_callbacks)
    other = globex.client("admin")
    assert other.get("/api/privacy/requests/").json() == []
    assert other.get(f"/api/privacy/requests/{data_request.pk}/").status_code == 404
