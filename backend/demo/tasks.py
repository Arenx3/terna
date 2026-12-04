"""Demo recordings, made by the `media` worker (the one with FFmpeg).

Nobody is filmed or recorded: the picture is FFmpeg's test pattern and the voice is
the synthetic one the transcription is evaluated with (espeak-ng, see
`answers/evaluation`). Once the file is in storage, the answer goes through the
same processing and transcription as a candidate's.
"""

import subprocess
import tempfile
from pathlib import Path

from django.conf import settings

from answers import services
from answers.evaluation import FOLDER
from answers.models import Answer
from core.storage import s3_client
from tenancy.tasks import tenant_task


@tenant_task(ignore_result=True)
def render_recording(company_id: str, answer_id: int, language: str, video: bool) -> str:
    answer = Answer.objects.filter(pk=answer_id).first()
    if answer is None or answer.media_status != Answer.MediaStatus.NONE:
        return "skipped"  # already made, or gone
    voice = FOLDER / f"{language}.flac"
    with tempfile.TemporaryDirectory(prefix="demo-") as folder:
        out = Path(folder) / "answer.webm"
        command = ["ffmpeg", "-nostdin", "-y", "-loglevel", "error"]
        if video:
            command += ["-f", "lavfi", "-i", "testsrc2=size=640x360:rate=24"]
        command += ["-i", str(voice)]
        if video:
            command += [
                "-map", "0:v", "-map", "1:a", "-shortest",
                "-c:v", "libvpx", "-b:v", "500k", "-deadline", "realtime", "-cpu-used", "8",
            ]  # fmt: skip
        command += ["-c:a", "libopus", "-b:a", "48k", str(out)]
        subprocess.run(command, check=True, timeout=300)  # noqa: S603 (fixed arguments)
        content_type = "video/webm" if video else "audio/webm"
        s3_client().upload_file(
            str(out),
            settings.STORAGE_BUCKET,
            answer.storage_key,
            ExtraArgs={"ContentType": content_type},
        )
        size = out.stat().st_size
    Answer.objects.filter(pk=answer_id).update(
        size=size, content_type=content_type, media_status=Answer.MediaStatus.PENDING
    )
    answer.refresh_from_db()
    services.schedule_processing(answer)
    return "rendered"
