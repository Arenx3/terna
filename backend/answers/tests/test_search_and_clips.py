"""Searching a job's spoken answers, by words and by meaning, and sharing a stretch of
one as a clip: within the job's team, respecting blind review, until it expires."""

import shutil
from datetime import timedelta

import pytest
from django.utils import timezone

from answers import search, tasks
from answers.models import Answer, Clip
from answers.tests.test_transcription import (  # noqa: F401 (pytest fixtures)
    listener,
    processed,
    transcribe,
    transcript_of,
    voice,
)
from events.models import AuditEvent, EventType
from tenancy.context import tenant_context

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs FFmpeg"),
]


@pytest.fixture
def asked(monkeypatch) -> list[str]:
    """The ml worker's queue for query meanings, run right away when the test says."""
    queued: list[str] = []
    monkeypatch.setattr(tasks.embed_query, "delay", queued.append)
    return queued


@pytest.fixture
def said(acme, job, token, candidate, voice, listener):  # noqa: F811 (fixtures)
    """Lucía's voice answer, transcribed and given its meaning. (The recording is a
    3-second tone; the stand-in hears 12.5 seconds of speech in it.)"""
    answer = processed(acme, candidate, token, voice)
    with tenant_context(acme.company.id):
        Answer.objects.filter(pk=answer.pk).update(duration_seconds=13)
    assert transcribe(acme, answer) == "ready"
    transcript = transcript_of(acme, answer)
    assert tasks.embed_transcript(str(acme.company.id), transcript.pk) == "embedded"
    return answer


def find(client, job, query: str):
    return client.get(f"/api/jobs/{job['id']}/answers/search/", {"q": query})


def application_id(acme, job) -> int:
    recruiter = acme.client("recruiter")
    return recruiter.get(f"/api/jobs/{job['id']}/applications/").json()[0]["id"]


def test_a_word_is_found_at_the_second_it_was_said(acme, job, said, asked):
    response = find(acme.client("recruiter"), job, "kubernetes")
    assert response.status_code == 200
    data = response.json()
    [hit] = data["results"]
    assert hit["match"] == "words"
    assert hit["candidate"] == "Lucía Torres"
    assert hit["question"] == {
        "id": said.question_id,
        "number": 1,
        "text": "Introduce yourself.",
    }
    assert (hit["start"], hit["end"]) == (8.0, 12.5)
    # "Llevé el pipeline nocturno a streaming con Kubernetes.": its 8th word, said at
    # 8.0 + 7 * 0.3 s by the stand-in.
    assert hit["at"] == pytest.approx(10.1)
    start, end = hit["highlights"][0]
    assert hit["text"][start:end] == "Kubernetes"
    # The meaning is asked once, of the ml worker; the words don't wait for it.
    assert data["meaning"] == "pending"
    assert asked == ["kubernetes"]


def test_spanish_words_are_found_in_their_other_forms(acme, job, said, asked):
    [hit] = find(acme.client("recruiter"), job, "pipelines nocturnos").json()["results"]
    start, end = hit["highlights"][1]
    assert hit["text"][start:end] == "nocturno"


def test_who_someone_is_cant_be_searched(acme, job, said, asked):
    # The search reads the redacted transcript: names, addresses and ages aren't in it.
    for personal in ("Lucía", "Torres", "lucia.torres@example.com", "29 años"):
        assert find(acme.client("recruiter"), job, personal).json()["results"] == []


@pytest.fixture
def related(model):
    """The stand-in model hears containers and Kubernetes as close, like the real one."""
    model.close("contenedores", "Kubernetes")


def test_answers_are_also_found_by_what_they_mean(acme, job, related, said, asked):
    recruiter = acme.client("recruiter")
    assert find(recruiter, job, "orquestar contenedores").json()["results"] == []

    # The ml worker works the query's meaning out; the next look has it.
    for query in asked:
        tasks.embed_query(query)
    data = find(recruiter, job, "orquestar contenedores").json()
    assert data["meaning"] == "ready"
    [hit] = data["results"]
    assert hit["match"] == "meaning"
    assert hit["at"] == hit["start"] == 8.0
    assert hit["highlights"] == []
    assert hit["similarity"] >= search.MIN_SIMILARITY


def test_a_blind_review_finds_what_was_said_not_who(acme, job, said, asked):
    recruiter = acme.client("recruiter")
    recruiter.patch(f"/api/jobs/{job['id']}/", {"blind_review": True}, format="json")
    response = find(recruiter, job, "nocturnos")
    [hit] = response.json()["results"]
    assert hit["candidate"].startswith("Candidat")
    body = response.content.decode()
    for personal in ("Lucía", "Torres", "lucia.torres"):
        assert personal not in body


def test_the_search_sees_only_whom_the_caller_may_see(acme, globex, job, said, asked):
    # Interviewers work candidate by candidate: no searching a whole job.
    assert find(acme.client("interviewer"), job, "kubernetes").status_code == 403
    # A hiring manager sees only the jobs they own.
    assert find(acme.client("hiring_manager"), job, "kubernetes").status_code == 404
    # Another company doesn't even see the job.
    assert find(globex.client("admin"), job, "kubernetes").status_code == 404
    assert find(acme.client("recruiter"), job, "k").json()["code"] == "search_too_short"


def share(acme, job, said, **body):
    recruiter = acme.client("recruiter")
    url = f"/api/applications/{application_id(acme, job)}/answers/{said.question_id}/clips/"
    return recruiter.post(url, {"start": 7.5, "end": 12.5, **body}, format="json")


def test_a_clip_opens_for_the_team_with_its_stretch(acme, job, said, deliver):
    response = share(acme, job, said, days=1)
    assert response.status_code == 201
    created = response.json()
    assert created["path"].startswith("/clips/")
    token = created["path"].removeprefix("/clips/")

    opened = acme.client("admin").get(f"/api/clips/{token}/")
    assert opened.status_code == 200
    clip = opened.json()
    assert (clip["start"], clip["end"]) == (7.5, 12.5)
    assert clip["candidate"] == "Lucía Torres"
    assert clip["question"]["text"] == "Introduce yourself."
    assert clip["answer"]["audio_url"]
    # Only the stretch: the lines it overlaps.
    assert [s["start"] for s in clip["answer"]["transcript"]["segments"]] == [3.4, 8.0]

    deliver()
    with tenant_context(acme.company.id):
        kinds = list(AuditEvent.objects.values_list("type", flat=True))
    assert EventType.CLIP_CREATED in kinds
    assert EventType.CLIP_VIEWED in kinds


def test_a_clip_is_a_real_stretch_of_a_processed_recording(acme, job, said):
    assert share(acme, job, said, start=5, end=4).json()["code"] == "clip_length"
    # A stretch of exactly one second is one, whatever floating point says.
    assert share(acme, job, said, start=0.64, end=1.64).status_code == 201
    assert share(acme, job, said, end=99).json()["code"] == "clip_out_of_range"
    assert share(acme, job, said, days=3).status_code == 400


def test_an_expired_clip_shows_nothing(acme, job, said):
    token = share(acme, job, said).json()["path"].removeprefix("/clips/")
    with tenant_context(acme.company.id):
        Clip.objects.update(expires_at=timezone.now() - timedelta(minutes=1))
    response = acme.client("recruiter").get(f"/api/clips/{token}/")
    assert response.status_code == 410
    assert response.json()["code"] == "clip_expired"
    assert "Kubernetes" not in response.content.decode()


def test_a_clip_stays_within_the_team_and_the_company(acme, globex, job, said):
    token = share(acme, job, said).json()["path"].removeprefix("/clips/")
    # Another company, an interviewer who can't see Lucía, an edited link: nothing.
    assert globex.client("admin").get(f"/api/clips/{token}/").status_code == 404
    assert acme.client("interviewer").get(f"/api/clips/{token}/").status_code == 404
    assert acme.client("recruiter").get(f"/api/clips/{token}x/").status_code == 404


def test_a_blind_clip_has_nothing_to_play_and_no_one_to_recognize(acme, job, said):
    token = share(acme, job, said).json()["path"].removeprefix("/clips/")
    recruiter = acme.client("recruiter")
    recruiter.patch(f"/api/jobs/{job['id']}/", {"blind_review": True}, format="json")
    response = recruiter.get(f"/api/clips/{token}/")
    clip = response.json()
    assert clip["hidden"] is True
    assert clip["answer"]["audio_url"] is None
    assert all(s["words"] == [] for s in clip["answer"]["transcript"]["segments"])
    body = response.content.decode()
    for revealing in ("X-Amz-", "Lucía", "Torres", "lucia.torres"):
        assert revealing not in body
