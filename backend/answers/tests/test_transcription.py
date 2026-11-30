"""Transcripts of recorded answers, on the `ml` worker: words with their times, the
language, personal data replaced before any AI reads them, and a reason when it fails.
Whisper itself is checked by `manage.py evaluate_transcription`; here a stand-in hears."""

import shutil
from datetime import timedelta
from pathlib import Path

import pytest
from botocore.exceptions import ClientError
from django.utils import timezone

from answers import media, services, tasks, transcription
from answers.models import Answer, Transcript, TranscriptSegment
from answers.tests.test_processing import answer_of, make_clip, process, team_answer
from answers.tests.test_recordings import question_ids, record
from tenancy.context import tenant_context

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs FFmpeg"),
]

SAID = [
    (0.0, 3.2, "Hola, me llamo Lucía Torres y tengo 29 años."),
    (3.4, 7.9, "Mi correo es lucia.torres@example.com, escríbanme."),
    (8.0, 12.5, "Llevé el pipeline nocturno a streaming con Kubernetes."),
]


def heard(segments=SAID, language="es") -> transcription.Result:
    return transcription.Result(
        language=language,
        language_probability=0.97,
        duration=12.5,
        segments=[
            transcription.Segment(
                start=start,
                end=end,
                text=text,
                confidence=0.9,
                words=[
                    transcription.Word(start + i * 0.3, start + i * 0.3 + 0.25, word, 0.95)
                    for i, word in enumerate(text.split())
                ],
            )
            for start, end, text in segments
        ],
    )


@pytest.fixture(scope="session")
def voice(tmp_path_factory) -> bytes:
    return make_clip(tmp_path_factory.mktemp("voice") / "voice.webm", seconds=3, video=False)


@pytest.fixture
def listener(monkeypatch):
    """Whisper's stand-in: says what the test wants, and notes what it was given."""

    class Listener:
        def __init__(self) -> None:
            self.result = heard()
            self.error: Exception | None = None
            self.files: list[Path] = []

        def __call__(self, audio):
            self.files.append(audio)
            assert Path(audio).stat().st_size > 0
            if self.error:
                raise self.error
            return self.result

    stand_in = Listener()
    monkeypatch.setattr(transcription, "transcribe", stand_in)
    return stand_in


def processed(acme, candidate, token, voice) -> Answer:
    """A voice answer, saved and processed: its speech is ready to transcribe."""
    first, *_ = question_ids(candidate, token)
    record(candidate, token, first, content=voice, fmt="audio", kind="audio/webm")
    answer = answer_of(acme, first)
    assert process(acme, answer) == "ready"
    return answer


def transcribe(acme, answer: Answer) -> str:
    return tasks.transcribe_answer(str(acme.company.id), answer.id)


def transcript_of(acme, answer: Answer) -> Transcript:
    with tenant_context(acme.company.id):
        return Transcript.objects.get(answer_id=answer.id)


def test_speech_is_transcribed_word_by_word(acme, job, token, candidate, voice, listener):
    answer = processed(acme, candidate, token, voice)
    # Processing hands the speech on: the transcript waits for the ml worker.
    assert transcript_of(acme, answer).status == Transcript.Status.PENDING
    assert team_answer(acme, job)["transcript"]["status"] == "pending"

    assert transcribe(acme, answer) == "ready"
    assert listener.files[0].name == "speech.flac"
    transcript = transcript_of(acme, answer)
    assert (transcript.language, transcript.language_probability) == ("es", 0.97)
    assert transcript.model == transcription.name()
    assert transcript.text.startswith("Hola, me llamo Lucía Torres")
    with tenant_context(acme.company.id):
        segments = list(TranscriptSegment.objects.filter(transcript=transcript))
    assert [(s.start, s.end) for s in segments] == [(0.0, 3.2), (3.4, 7.9), (8.0, 12.5)]
    assert segments[2].words[-1][2] == "Kubernetes."
    assert all(len(word) == 4 for segment in segments for word in segment.words)

    # Before any AI reads it, it loses the personal data, like a résumé.
    assert "Lucía" not in transcript.redacted
    assert "lucia.torres@example.com" not in transcript.redacted
    assert "29 años" not in transcript.redacted
    assert "Kubernetes" in transcript.redacted

    # Again: nothing to do.
    assert transcribe(acme, answer) == "skipped"


def test_the_team_reads_it_and_a_blind_review_hides_who(
    acme, job, token, candidate, voice, listener
):
    answer = processed(acme, candidate, token, voice)
    transcribe(acme, answer)
    shown = team_answer(acme, job)["transcript"]
    assert shown["status"] == "ready"
    assert shown["language"] == "es"
    assert [s["start"] for s in shown["segments"]] == [0.0, 3.4, 8.0]
    assert "Lucía Torres" in shown["text"]

    recruiter = acme.client("recruiter")
    recruiter.patch(f"/api/jobs/{job['id']}/", {"blind_review": True}, format="json")
    blind = team_answer(acme, job)["transcript"]
    said = blind["text"] + " ".join(s["text"] for s in blind["segments"])
    for personal in ("Lucía", "Torres", "lucia.torres@example.com", "29 años"):
        assert personal not in said
    assert "Kubernetes" in said

    # The candidate's own page doesn't carry it.
    page = candidate.get(f"/api/answers/{token}/").json()
    assert page["questions"][0]["answer"]["transcript"] is None


def test_a_blind_review_gets_nothing_to_play_and_no_one_to_recognize(
    acme, job, token, candidate, listener, tmp_path
):
    """A video answer, processed and transcribed, as a blind reviewer's browser gets it."""
    first, *_ = question_ids(candidate, token)
    video = make_clip(tmp_path / "video.webm", seconds=3, video=True)
    record(candidate, token, first, content=video, seconds=3)
    answer = answer_of(acme, first)
    assert process(acme, answer) == "ready"
    assert transcribe(acme, answer) == "ready"

    recruiter = acme.client("recruiter")
    application = recruiter.get(f"/api/jobs/{job['id']}/applications/").json()[0]
    url = f"/api/applications/{application['id']}/answers/"

    # Open: the video, and each word with its moment, to follow it and jump to it.
    seen = recruiter.get(url).json()["questions"][0]["answer"]
    assert seen["stream_url"]
    assert seen["thumbnail_url"]
    last = seen["transcript"]["segments"][2]["words"][-1]
    assert last["text"] == "Kubernetes."
    assert last["start"] < last["end"] <= 12.5

    recruiter.patch(f"/api/jobs/{job['id']}/", {"blind_review": True}, format="json")
    response = recruiter.get(url)
    blind = response.json()["questions"][0]["answer"]
    for link in ("media_url", "stream_url", "audio_url", "thumbnail_url"):
        assert blind[link] is None
    assert all(segment["words"] == [] for segment in blind["transcript"]["segments"])
    # Nowhere in the response: no link to a face or a voice, no name, no address, no age.
    body = response.content.decode()
    for revealing in ("X-Amz-", "/api/media/", "Lucía", "Torres", "lucia.torres", "29 años"):
        assert revealing not in body
    assert "Kubernetes" in body


def test_a_new_take_starts_the_transcript_over(acme, job, token, candidate, voice, listener):
    answer = processed(acme, candidate, token, voice)
    attempt, key, _ = tasks._claim_transcript(str(acme.company.id), answer.id)
    # The candidate records again while the first take is transcribed.
    record(candidate, token, answer.question_id, content=voice, fmt="audio", kind="audio/webm")
    with tenant_context(acme.company.id):
        assert not Transcript.objects.filter(answer_id=answer.id).exists()
    late = tasks._finish_transcript(
        str(acme.company.id), answer.id, attempt, key, Transcript.Status.READY, result=heard()
    )
    assert late is False
    assert team_answer(acme, job)["transcript"] is None


def test_a_model_that_wont_load_fails_with_its_reason(acme, job, token, candidate, voice, listener):
    answer = processed(acme, candidate, token, voice)
    listener.error = transcription.TranscriptionError("model", "OSError: not on disk")
    assert transcribe(acme, answer) == "failed"
    transcript = transcript_of(acme, answer)
    assert (transcript.status, transcript.reason) == ("failed", "model")
    assert team_answer(acme, job)["transcript"]["reason"] == "model"


def test_silence_is_an_empty_transcript_not_a_failure(acme, job, token, candidate, voice, listener):
    answer = processed(acme, candidate, token, voice)
    listener.result = heard(segments=[], language="")
    assert transcribe(acme, answer) == "ready"
    transcript = transcript_of(acme, answer)
    assert (transcript.text, transcript.segments.count()) == ("", 0)


def test_storage_hiccups_are_retried(acme, job, token, candidate, voice, listener, monkeypatch):
    answer = processed(acme, candidate, token, voice)

    def down(*args, **kwargs):
        raise ClientError({"Error": {"Code": "503", "Message": "Slow down"}}, "GetObject")

    monkeypatch.setattr(media, "download", down)
    assert transcribe(acme, answer) == "retrying"
    transcript = transcript_of(acme, answer)
    assert (transcript.status, transcript.reason) == ("pending", "storage")


def test_lost_and_stalled_transcripts_go_again(acme, job, token, candidate, voice, listener):
    answer = processed(acme, candidate, token, voice)
    with tenant_context(acme.company.id):
        assert services.recover_transcripts() == 0  # its kick is on the way
        Transcript.objects.filter(answer_id=answer.id).update(
            updated_at=timezone.now() - services.LOST_AFTER - timedelta(minutes=1)
        )
        assert services.recover_transcripts() == 1
        Transcript.objects.filter(answer_id=answer.id).update(
            status=Transcript.Status.PROCESSING,
            attempts=1,
            started_at=timezone.now() - services.TRANSCRIPT_STALE_AFTER - timedelta(minutes=1),
        )
        assert services.recover_transcripts() == 1
    assert transcribe(acme, answer) == "ready"
    assert transcript_of(acme, answer).attempts == 2


def test_spanish_or_english_win_when_whisper_hesitates():
    class Model:
        def __init__(self, heard) -> None:
            self.heard = heard

        def detect_language(self, audio):
            return self.heard

    hesitant = Model(("pt", 0.41, [("pt", 0.41), ("es", 0.35), ("gl", 0.12), ("en", 0.02)]))
    assert transcription._language(hesitant, None) == ("es", 0.35)
    sure = Model(("fr", 0.92, [("fr", 0.92), ("en", 0.03)]))
    assert transcription._language(sure, None) == ("fr", 0.92)
    unsure_english = Model(("en", 0.3, [("en", 0.3), ("de", 0.2)]))
    assert transcription._language(unsure_english, None) == ("en", 0.3)
