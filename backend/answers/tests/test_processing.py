"""Recordings processed on the `media` worker: HLS and a thumbnail for video, AAC for
voice, 16 kHz audio for both, the real length, and a reason when it can't be done."""

import json
import shutil
import subprocess
from datetime import timedelta
from pathlib import Path

import pytest
from botocore.exceptions import ClientError
from django.conf import settings
from django.utils import timezone
from rest_framework.test import APIClient

from answers import media, services, tasks
from answers.models import Answer
from answers.tests.test_recordings import WEBM, question_ids, record
from core.storage import s3_client
from jobs.models import Question
from tenancy.context import tenant_context

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs FFmpeg"),
]


def make_clip(path: Path, *, seconds: int, video: bool) -> bytes:
    """A recording like a browser's: VP8 and Opus in WebM, a test pattern and a tone."""
    inputs = ["-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000"]
    codecs = ["-c:a", "libopus"]
    if video:
        inputs = ["-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30", *inputs]
        codecs = ["-c:v", "libvpx", "-deadline", "realtime", "-cpu-used", "8", *codecs]
    command = ["ffmpeg", "-loglevel", "error", "-y", *inputs, "-t", str(seconds), *codecs]
    subprocess.run([*command, str(path)], check=True)  # noqa: S603
    return path.read_bytes()


@pytest.fixture(scope="session")
def clips(tmp_path_factory) -> dict[str, bytes]:
    folder = tmp_path_factory.mktemp("clips")
    return {
        "video": make_clip(folder / "video.webm", seconds=4, video=True),
        "voice": make_clip(folder / "voice.webm", seconds=3, video=False),
        "long_voice": make_clip(folder / "long.webm", seconds=20, video=False),
    }


def answer_of(acme, question_id: int) -> Answer:
    with tenant_context(acme.company.id):
        return Answer.objects.get(question_id=question_id)


def refresh(acme, answer: Answer) -> None:
    with tenant_context(acme.company.id):
        answer.refresh_from_db()


def process(acme, answer: Answer) -> str:
    return tasks.process_recording(str(acme.company.id), answer.id)


def stored(prefix: str) -> set[str]:
    listed = s3_client().list_objects_v2(Bucket=settings.STORAGE_BUCKET, Prefix=prefix)
    return {item["Key"][len(prefix) :] for item in listed.get("Contents", [])}


def team_answer(acme, job) -> dict:
    recruiter = acme.client("recruiter")
    application = recruiter.get(f"/api/jobs/{job['id']}/applications/").json()[0]
    data = recruiter.get(f"/api/applications/{application['id']}/answers/").json()
    return data["questions"][0]["answer"]


def test_a_video_becomes_hls_a_thumbnail_and_speech(acme, job, token, candidate, clips):
    first, *_ = question_ids(candidate, token)
    record(candidate, token, first, content=clips["video"], seconds=9)
    answer = answer_of(acme, first)
    assert answer.media_status == Answer.MediaStatus.PENDING
    assert team_answer(acme, job)["media_status"] == "pending"

    assert process(acme, answer) == "ready"
    refresh(acme, answer)
    assert answer.media_status == Answer.MediaStatus.READY
    assert answer.media_renditions == [
        {"width": 640, "height": 360},
        {"width": 1280, "height": 720},
    ]
    # The file's length, not the one the browser said.
    assert answer.duration_seconds == 4
    files = stored(media.derived_prefix(answer.storage_key))
    assert {"hls/master.m3u8", "hls/360p/index.m3u8", "hls/720p/index.m3u8"} <= files
    assert any(name.startswith("hls/720p/seg_") for name in files)
    assert {"thumbnail.jpg", "speech.flac"} <= files
    # Speech for the transcription: one channel, 16 kHz.
    speech = s3_client().generate_presigned_url(
        "get_object",
        Params={
            "Bucket": settings.STORAGE_BUCKET,
            "Key": media.derived_prefix(answer.storage_key) + media.SPEECH,
        },
    )
    probed = json.loads(
        subprocess.run(  # noqa: S603
            ["ffprobe", "-v", "error", "-of", "json", "-show_streams", speech],  # noqa: S607
            capture_output=True,
            check=True,
        ).stdout
    )["streams"][0]
    assert (probed["channels"], probed["sample_rate"]) == (1, "16000")

    # Again: nothing to do.
    assert process(acme, answer) == "skipped"


def test_the_team_streams_it_unless_the_review_is_blind(acme, job, token, candidate, clips):
    first, *_ = question_ids(candidate, token)
    record(candidate, token, first, content=clips["video"])
    process(acme, answer_of(acme, first))

    answer = team_answer(acme, job)
    assert answer["media_status"] == "ready"
    assert answer["stream_url"].startswith("/api/media/")
    assert answer["thumbnail_url"].startswith("http")
    assert answer["audio_url"] is None

    # The playlists need no login (Safari's player can't send one), only the token.
    anonymous = APIClient()
    master = anonymous.get(answer["stream_url"])
    assert master.status_code == 200
    assert master["Content-Type"] == "application/vnd.apple.mpegurl"
    assert "360p/index.m3u8" in master.content.decode()
    rendition = anonymous.get(answer["stream_url"].replace("master.m3u8", "720p/index.m3u8"))
    lines = rendition.content.decode().splitlines()
    segments = [line for line in lines if not line.startswith("#")]
    assert segments
    assert all(line.startswith("http") and "X-Amz-Signature" in line for line in segments)
    # A token that wasn't signed here opens nothing.
    forged = answer["stream_url"].split("/")
    forged[3] = forged[3][:-4] + "abcd"
    assert anonymous.get("/".join(forged)).status_code == 404

    recruiter = acme.client("recruiter")
    recruiter.patch(f"/api/jobs/{job['id']}/", {"blind_review": True}, format="json")
    blind = team_answer(acme, job)
    assert (blind["stream_url"], blind["thumbnail_url"], blind["media_url"]) == (None, None, None)


def test_a_voice_answer_skips_the_picture(acme, job, token, candidate, clips):
    first, *_ = question_ids(candidate, token)
    record(candidate, token, first, content=clips["voice"], fmt="audio", kind="audio/webm")
    answer = answer_of(acme, first)
    assert process(acme, answer) == "ready"
    refresh(acme, answer)
    assert answer.media_renditions == []
    assert answer.duration_seconds == 3
    assert stored(media.derived_prefix(answer.storage_key)) == {"voice.m4a", "speech.flac"}
    shown = team_answer(acme, job)
    assert shown["audio_url"].startswith("http")
    assert (shown["stream_url"], shown["thumbnail_url"]) == (None, None)


def test_a_damaged_file_fails_with_its_reason(acme, job, token, candidate):
    first, *_ = question_ids(candidate, token)
    # It starts like a WebM, so the upload takes it; the rest is noise.
    record(candidate, token, first, content=WEBM + bytes(range(256)) * 64)
    answer = answer_of(acme, first)
    assert process(acme, answer) == "failed"
    refresh(acme, answer)
    assert answer.media_status == Answer.MediaStatus.FAILED
    assert answer.media_reason == Answer.MediaReason.UNREADABLE
    assert answer.media_detail
    assert stored(media.derived_prefix(answer.storage_key)) == set()
    shown = team_answer(acme, job)
    assert (shown["media_status"], shown["media_reason"]) == ("failed", "unreadable")


def test_longer_than_the_question_allows_fails(acme, job, token, candidate, clips, monkeypatch):
    first, *_ = question_ids(candidate, token)
    with tenant_context(acme.company.id):
        Question.objects.filter(pk=first).update(max_seconds=15)
    # The browser said 15 s; the file runs 20.
    record(
        candidate,
        token,
        first,
        content=clips["long_voice"],
        fmt="audio",
        kind="audio/webm",
        seconds=15,
    )
    monkeypatch.setattr(media, "DURATION_GRACE_SECONDS", 0)
    answer = answer_of(acme, first)
    assert process(acme, answer) == "failed"
    refresh(acme, answer)
    assert answer.media_reason == Answer.MediaReason.TOO_LONG
    assert "20 s" in answer.media_detail


def test_storage_hiccups_are_retried(acme, job, token, candidate, clips, monkeypatch):
    first, *_ = question_ids(candidate, token)
    record(candidate, token, first, content=clips["voice"], fmt="audio", kind="audio/webm")
    answer = answer_of(acme, first)

    def down(*args, **kwargs):
        raise ClientError({"Error": {"Code": "503", "Message": "Slow down"}}, "GetObject")

    monkeypatch.setattr(media, "download", down)
    retried = []
    monkeypatch.setattr(tasks.process_recording, "apply_async", lambda *a, **k: retried.append(k))
    assert process(acme, answer) == "retrying"
    refresh(acme, answer)
    assert (answer.media_status, answer.media_reason) == ("pending", "storage")


def test_a_new_take_replaces_the_one_being_processed(acme, job, token, candidate, clips):
    first, *_ = question_ids(candidate, token)
    record(candidate, token, first, content=clips["voice"], fmt="audio", kind="audio/webm")
    answer = answer_of(acme, first)
    attempt, key, _, _ = tasks._claim(str(acme.company.id), answer.id)
    # The candidate records again while the first take is processed.
    record(candidate, token, first, content=clips["voice"], fmt="audio", kind="audio/webm")
    late = tasks._finish(
        str(acme.company.id), answer.id, attempt, key, Answer.MediaStatus.READY, duration=3
    )
    assert late is False
    refresh(acme, answer)
    assert answer.storage_key != key
    assert answer.media_status == Answer.MediaStatus.PENDING


def test_lost_and_stalled_recordings_go_again(acme, job, token, candidate, clips, monkeypatch):
    first, *_ = question_ids(candidate, token)
    record(candidate, token, first, content=clips["voice"], fmt="audio", kind="audio/webm")
    answer = answer_of(acme, first)
    scheduled = []
    monkeypatch.setattr(services, "schedule_processing", scheduled.append)
    with tenant_context(acme.company.id):
        # Just saved: its kick is on the way.
        assert services.recover_processing() == 0
        Answer.objects.filter(pk=answer.id).update(
            updated_at=timezone.now() - services.LOST_AFTER - timedelta(minutes=1)
        )
        assert services.recover_processing() == 1
        # A worker died halfway: after a while, it's picked up again.
        Answer.objects.filter(pk=answer.id).update(
            media_status=Answer.MediaStatus.PROCESSING,
            media_attempts=1,
            media_started_at=timezone.now() - services.STALE_AFTER - timedelta(minutes=1),
        )
        assert services.recover_processing() == 1
    assert process(acme, answer) == "ready"
    refresh(acme, answer)
    assert answer.media_attempts == 2
