"""Recorded answers in object storage. The browser uploads straight to storage with a
signed URL; Django signs it, then reads a few bytes to check the file is really audio
or video, as the résumés are checked."""

import uuid

from botocore.exceptions import ClientError
from django.conf import settings
from django.core import signing

from candidates.storage import INCOMING_PREFIX, download_url, upload_url
from core.storage import s3_client

TICKET_SALT = "answers.recording-upload"
TICKET_MAX_AGE = 60 * 60
# Generous for a few minutes of browser video (VP8/VP9 or H.264), tight for audio.
MAX_BYTES = {"video": 200 * 1024 * 1024, "audio": 30 * 1024 * 1024}
# What browsers' MediaRecorder produces: WebM in Chrome and Firefox, MP4 in Safari.
CONTENT_TYPES = {
    "video": {"video/webm": "webm", "video/mp4": "mp4"},
    "audio": {"audio/webm": "webm", "audio/ogg": "ogg", "audio/mp4": "m4a"},
}
# Recordings may run a moment past the limit: the timer and the recorder stop apart.
DURATION_GRACE_SECONDS = 5


class InvalidRecordingError(ValueError):
    """The upload is missing, empty, too big, or not really audio or video."""


def content_type_for(fmt: str, content_type: str) -> str | None:
    """The type to sign for, without codec parameters ("video/webm;codecs=vp9")."""
    base = content_type.split(";")[0].strip().lower()
    return base if base in CONTENT_TYPES.get(fmt, {}) else None


def ticket(*, request_id: int, question_id: int, fmt: str, content_type: str, company_id) -> dict:
    extension = CONTENT_TYPES[fmt][content_type]
    key = f"{INCOMING_PREFIX}{company_id}/{uuid.uuid4()}.{extension}"
    signed = signing.dumps(
        {"k": key, "r": request_id, "q": question_id, "f": fmt, "t": content_type},
        salt=TICKET_SALT,
    )
    return {"upload_url": upload_url(key, content_type), "ticket": signed}


def read_ticket(value: str, *, request_id: int, question_id: int) -> dict:
    try:
        data = signing.loads(value, salt=TICKET_SALT, max_age=TICKET_MAX_AGE)
    except signing.BadSignature as exc:
        raise InvalidRecordingError("bad_ticket") from exc
    if data["r"] != request_id or data["q"] != question_id:
        raise InvalidRecordingError("bad_ticket")
    return data


def _looks_like(head: bytes, content_type: str) -> bool:
    if content_type.endswith("webm"):
        return head.startswith(b"\x1a\x45\xdf\xa3")  # EBML, the WebM/Matroska header
    if content_type == "audio/ogg":
        return head.startswith(b"OggS")
    return head[4:8] == b"ftyp"  # MP4 and M4A


def inspect(key: str, fmt: str, content_type: str) -> int:
    """The upload's size, after checking its bytes say what its type says."""
    client = s3_client()
    try:
        size = client.head_object(Bucket=settings.STORAGE_BUCKET, Key=key)["ContentLength"]
    except ClientError as exc:
        raise InvalidRecordingError("missing") from exc
    if size == 0:
        raise InvalidRecordingError("empty")
    if size > MAX_BYTES[fmt]:
        raise InvalidRecordingError("too_large")
    head = client.get_object(Bucket=settings.STORAGE_BUCKET, Key=key, Range="bytes=0-15")[
        "Body"
    ].read()
    if not _looks_like(head, content_type):
        raise InvalidRecordingError("wrong_type")
    return size


def promote(key: str, company_id, extension: str) -> str:
    final = f"answers/{company_id}/{uuid.uuid4()}.{extension}"
    client = s3_client()
    client.copy_object(
        Bucket=settings.STORAGE_BUCKET,
        Key=final,
        CopySource={"Bucket": settings.STORAGE_BUCKET, "Key": key},
    )
    client.delete_object(Bucket=settings.STORAGE_BUCKET, Key=key)
    return final


def discard(key: str) -> None:
    if key:
        s3_client().delete_object(Bucket=settings.STORAGE_BUCKET, Key=key)


def playback_url(key: str, content_type: str) -> str:
    extension = key.rsplit(".", 1)[-1]
    return download_url(key, f"answer.{extension}", inline=True)
