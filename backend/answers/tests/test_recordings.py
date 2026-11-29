"""Recorded answers: uploaded straight to storage, checked by their bytes, limited in
takes and length."""

import re

import pytest
from django.conf import settings
from django.core import mail, signing
from rest_framework.test import APIClient

from answers import media
from core.storage import s3_client

pytestmark = pytest.mark.django_db

WEBM = b"\x1a\x45\xdf\xa3" + b"\x00" * 60  # the EBML header WebM files start with
MP4 = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 60

QUESTIONS = [
    {"text": "Introduce yourself.", "formats": ["audio", "video"], "attempts": 2},
    {"text": "Why us?", "formats": ["text"]},
    {"text": "One take only.", "formats": ["video"], "attempts": 1, "max_seconds": 30},
]


@pytest.fixture
def job(acme, job_payload):
    client = acme.client("recruiter")
    job = client.post("/api/jobs/", job_payload(questions=QUESTIONS), format="json").json()
    client.post(f"/api/jobs/{job['id']}/publish/")
    return job


def invite(acme, job, deliver) -> str:
    recruiter = acme.client("recruiter")
    application = recruiter.get(f"/api/jobs/{job['id']}/applications/").json()[0]
    mail.outbox.clear()
    recruiter.post(f"/api/applications/{application['id']}/answers/invite/")
    deliver()
    [message] = [m for m in mail.outbox if "/answers/" in m.body]
    return re.search(r"/answers/(\S+)", message.body).group(1)


@pytest.fixture
def token(acme, job, instant, deliver) -> str:
    from candidates.tests.conftest import Visitor

    visitor = Visitor(acme, job)
    assert visitor.apply(visitor.upload(b"%PDF-1.4 minimal")).status_code == 202
    deliver()
    return invite(acme, job, deliver)


@pytest.fixture
def candidate() -> APIClient:
    return APIClient()


def question_ids(candidate, token) -> list[int]:
    return [q["id"] for q in candidate.get(f"/api/answers/{token}/").json()["questions"]]


def take(candidate, token, question_id, fmt="video"):
    return candidate.post(
        f"/api/answers/{token}/questions/{question_id}/takes/", {"format": fmt}, format="json"
    )


def record(
    candidate,
    token,
    question_id,
    *,
    content=WEBM,
    fmt="video",
    kind="video/webm",
    seconds=42,
    start=True,
):
    """What the browser does: start a take, ask where to upload it, upload it, then
    keep it as the answer."""
    if start:
        started = take(candidate, token, question_id, fmt)
        if started.status_code != 200:
            return started
    response = candidate.post(
        f"/api/answers/{token}/questions/{question_id}/upload/",
        {"format": fmt, "content_type": f"{kind};codecs=vp9", "size": len(content)},
        format="json",
    )
    if response.status_code != 201:
        return response
    upload = response.json()
    assert upload["content_type"] == kind
    key = signing.loads(upload["ticket"], salt=media.TICKET_SALT)["k"]
    s3_client().put_object(Bucket=settings.STORAGE_BUCKET, Key=key, Body=content, ContentType=kind)
    return candidate.put(
        f"/api/answers/{token}/questions/{question_id}/",
        {"format": fmt, "upload": upload["ticket"], "duration_seconds": seconds},
        format="json",
    )


def test_a_recording_is_uploaded_checked_and_kept(acme, job, token, candidate):
    first, *_ = question_ids(candidate, token)
    response = record(candidate, token, first)
    assert response.status_code == 200
    question = response.json()["questions"][0]
    assert question["takes_used"] == 1
    answer = question["answer"]
    assert (answer["format"], answer["duration_seconds"]) == ("video", 42)
    assert answer["media_url"].startswith("http")
    # A second take replaces the first, and counts.
    again = record(candidate, token, first, content=MP4, kind="video/mp4", seconds=50)
    assert again.json()["questions"][0]["takes_used"] == 2
    assert again.json()["questions"][0]["answer"]["duration_seconds"] == 50


def test_a_file_that_isnt_a_recording_is_refused(token, candidate):
    first, *_ = question_ids(candidate, token)
    response = record(candidate, token, first, content=b"%PDF-1.4 not a video" * 4)
    assert response.status_code == 400
    assert response.json()["code"] == "invalid_recording"


def test_a_take_counts_when_it_starts(acme, job, token, candidate, deliver):
    _, _, once = question_ids(candidate, token)
    # Nothing to upload without a take.
    unstarted = record(candidate, token, once, start=False)
    assert (unstarted.status_code, unstarted.json()["code"]) == (409, "take_not_started")
    # The only take starts, then the page reloads before it's saved: it's spent.
    assert take(candidate, token, once).json()["questions"][2]["takes_used"] == 1
    spent = take(candidate, token, once)
    assert (spent.status_code, spent.json()["code"]) == (409, "no_takes_left")
    # The take that started can still be saved.
    assert record(candidate, token, once, start=False, seconds=20).status_code == 200
    # Inviting again gives back takes only where nothing was saved.
    first, _, _ = question_ids(candidate, token)
    assert take(candidate, token, first).status_code == 200
    renewed = invite(acme, job, deliver)
    questions = candidate.get(f"/api/answers/{renewed}/").json()["questions"]
    assert [q["takes_used"] for q in questions] == [0, 0, 1]


def test_takes_formats_and_length_are_enforced(token, candidate):
    first, written, once = question_ids(candidate, token)
    refused = record(candidate, token, written)  # text only
    assert (refused.status_code, refused.json()["code"]) == (400, "format_not_allowed")
    assert record(candidate, token, once, seconds=31).status_code == 200  # within grace
    no_more = record(candidate, token, once)
    assert no_more.status_code == 409
    assert no_more.json()["code"] == "no_takes_left"
    too_long = record(candidate, token, first, seconds=10 * 60)
    assert (too_long.status_code, too_long.json()["code"]) == (400, "too_long")
    unsupported = candidate.post(
        f"/api/answers/{token}/questions/{first}/upload/",
        {"format": "video", "content_type": "video/x-msvideo", "size": 100},
        format="json",
    )
    assert unsupported.json()["code"] == "unsupported_recording"


def test_the_team_plays_it_unless_the_review_is_blind(acme, job, token, candidate):
    first, *_ = question_ids(candidate, token)
    record(candidate, token, first)
    recruiter = acme.client("recruiter")
    application = recruiter.get(f"/api/jobs/{job['id']}/applications/").json()[0]
    answers = recruiter.get(f"/api/applications/{application['id']}/answers/").json()
    assert answers["questions"][0]["answer"]["media_url"]
    assert answers["questions"][0]["takes_used"] == 1

    recruiter.patch(f"/api/jobs/{job['id']}/", {"blind_review": True}, format="json")
    blind = recruiter.get(f"/api/applications/{application['id']}/answers/").json()
    assert blind["questions"][0]["answer"]["media_url"] is None
