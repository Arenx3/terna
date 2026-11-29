"""Recorded answers in object storage. The browser uploads straight to storage, in
parts, with signed URLs; Django never sees the bytes. A cut connection, or a reload,
resumes from the last part storage confirmed. Keeping the recording checks a few of
its bytes, so it's really audio or video, as the résumés are checked."""

import math
import re
import uuid
from datetime import timedelta
from pathlib import Path

from botocore.exceptions import ClientError
from django.conf import settings
from django.core import signing
from django.utils import timezone

from candidates.storage import INCOMING_PREFIX, download_url
from core.storage import s3_client

TICKET_SALT = "answers.recording-upload"
# An upload can resume for this long; after it, storage drops its parts.
TICKET_MAX_AGE = 12 * 60 * 60
# Storage's smallest part (all but the last). Small parts lose less when a connection drops.
PART_BYTES = 5 * 1024 * 1024
# Signed part URLs handed out at a time: each round asks storage again what arrived.
PARTS_PER_ROUND = 10
PART_URL_SECONDS = 60 * 60
# Generous for a few minutes of browser video (VP8/VP9 or H.264), tight for audio.
MAX_BYTES = {"video": 200 * 1024 * 1024, "audio": 30 * 1024 * 1024}
# What browsers' MediaRecorder produces: WebM in Chrome and Firefox, MP4 in Safari.
CONTENT_TYPES = {
    "video": {"video/webm": "webm", "video/mp4": "mp4"},
    "audio": {"audio/webm": "webm", "audio/ogg": "ogg", "audio/mp4": "m4a"},
}
# Recordings may run a moment past the limit: the timer and the recorder stop apart.
DURATION_GRACE_SECONDS = 5
HEAD_BYTES = 64
# The EBML DocType element saying the Matroska file is a WebM.
WEBM_DOCTYPE = re.compile(rb"\x42\x82[\x80-\xff]webm")


class InvalidRecordingError(ValueError):
    """The upload is missing, empty, too big, or not really audio or video."""


class UploadGoneError(Exception):
    """The upload expired, or storage dropped it: start a new one."""


class IncompleteUploadError(Exception):
    """Some parts haven't arrived yet."""


def content_type_for(fmt: str, content_type: str) -> str | None:
    """The type to sign for, without codec parameters ("video/webm;codecs=vp9")."""
    base = content_type.split(";")[0].strip().lower()
    return base if base in CONTENT_TYPES.get(fmt, {}) else None


def part_count(size: int) -> int:
    return max(1, math.ceil(size / PART_BYTES))


def _part_bytes(number: int, size: int) -> int:
    """How big part `number` must be: full parts, then whatever is left."""
    count = part_count(size)
    return PART_BYTES if number < count else size - PART_BYTES * (count - 1)


def begin(
    *, request_id: int, question_id: int, fmt: str, content_type: str, size: int, company_id
) -> str:
    """Open an upload in storage; the ticket says which, and what it may hold."""
    extension = CONTENT_TYPES[fmt][content_type]
    key = f"{INCOMING_PREFIX}{company_id}/{uuid.uuid4()}.{extension}"
    upload_id = s3_client().create_multipart_upload(
        Bucket=settings.STORAGE_BUCKET, Key=key, ContentType=content_type
    )["UploadId"]
    return signing.dumps(
        {
            "k": key,
            "u": upload_id,
            "r": request_id,
            "q": question_id,
            "f": fmt,
            "t": content_type,
            "s": size,
        },
        salt=TICKET_SALT,
    )


def read_ticket(value: str, *, request_id: int, question_id: int) -> dict:
    try:
        data = signing.loads(value, salt=TICKET_SALT, max_age=TICKET_MAX_AGE)
    except signing.SignatureExpired as exc:
        raise UploadGoneError from exc
    except signing.BadSignature as exc:
        raise InvalidRecordingError("bad_ticket") from exc
    if data["r"] != request_id or data["q"] != question_id:
        raise InvalidRecordingError("bad_ticket")
    return data


def _gone(exc: ClientError) -> bool:
    return exc.response.get("Error", {}).get("Code") in {"NoSuchUpload", "NoSuchKey", "404"}


def _arrived(upload: dict) -> dict[int, str]:
    """The parts storage has, by number, with their ETags. A part of the wrong size
    doesn't count: the browser sends it again."""
    client = s3_client()
    arrived: dict[int, str] = {}
    marker = 0
    try:
        while True:
            page = client.list_parts(
                Bucket=settings.STORAGE_BUCKET,
                Key=upload["k"],
                UploadId=upload["u"],
                PartNumberMarker=marker,
            )
            for part in page.get("Parts", []):
                number = part["PartNumber"]
                if number <= part_count(upload["s"]) and part["Size"] == _part_bytes(
                    number, upload["s"]
                ):
                    arrived[number] = part["ETag"]
            if not page.get("IsTruncated"):
                return arrived
            marker = page["NextPartNumberMarker"]
    except ClientError as exc:
        if _gone(exc):
            raise UploadGoneError from exc
        raise


def progress(upload: dict) -> dict:
    """Where an upload stands, and signed URLs for the next parts it's missing."""
    arrived = _arrived(upload)
    missing = [n for n in range(1, part_count(upload["s"]) + 1) if n not in arrived]
    public = s3_client(public=True)
    urls = [
        {
            "part_number": number,
            "url": public.generate_presigned_url(
                "upload_part",
                Params={
                    "Bucket": settings.STORAGE_BUCKET,
                    "Key": upload["k"],
                    "UploadId": upload["u"],
                    "PartNumber": number,
                },
                ExpiresIn=PART_URL_SECONDS,
            ),
        }
        for number in missing[:PARTS_PER_ROUND]
    ]
    return {
        "part_size": PART_BYTES,
        "part_count": part_count(upload["s"]),
        "uploaded": sorted(arrived),
        "urls": urls,
    }


def _exists(key: str) -> bool:
    try:
        s3_client().head_object(Bucket=settings.STORAGE_BUCKET, Key=key)
    except ClientError:
        return False
    return True


def complete(upload: dict) -> None:
    """Join the parts into one file, once every one has arrived."""
    try:
        arrived = _arrived(upload)
    except UploadGoneError:
        # Joined already, by a request whose answer never reached the browser.
        if _exists(upload["k"]):
            return
        raise
    if len(arrived) != part_count(upload["s"]):
        raise IncompleteUploadError
    s3_client().complete_multipart_upload(
        Bucket=settings.STORAGE_BUCKET,
        Key=upload["k"],
        UploadId=upload["u"],
        MultipartUpload={
            "Parts": [{"PartNumber": n, "ETag": etag} for n, etag in sorted(arrived.items())]
        },
    )


def _looks_like(head: bytes, content_type: str) -> bool:
    if content_type.endswith("webm"):
        # EBML, the Matroska header, declaring a WebM.
        return head.startswith(b"\x1a\x45\xdf\xa3") and bool(WEBM_DOCTYPE.search(head))
    if content_type == "audio/ogg":
        return head.startswith(b"OggS")
    return head[4:8] == b"ftyp"  # MP4 and M4A


def inspect(upload: dict) -> int:
    """The upload's size, after checking it's what was announced, and that its bytes
    say what its type says."""
    key, fmt, content_type = upload["k"], upload["f"], upload["t"]
    client = s3_client()
    try:
        size = client.head_object(Bucket=settings.STORAGE_BUCKET, Key=key)["ContentLength"]
    except ClientError as exc:
        raise InvalidRecordingError("missing") from exc
    if size == 0:
        raise InvalidRecordingError("empty")
    if size > MAX_BYTES[fmt] or size != upload["s"]:
        raise InvalidRecordingError("wrong_size")
    head = client.get_object(
        Bucket=settings.STORAGE_BUCKET, Key=key, Range=f"bytes=0-{HEAD_BYTES - 1}"
    )["Body"].read()
    if not _looks_like(head, content_type):
        raise InvalidRecordingError("wrong_type")
    return size


def final_key(upload: dict, company_id) -> str:
    """Where a kept recording lives. Derived from the upload, so a retried request
    finds the recording it already kept."""
    name = upload["k"].rsplit("/", 1)[-1]
    return f"answers/{company_id}/{name}"


def promote(upload: dict, company_id) -> str:
    final = final_key(upload, company_id)
    client = s3_client()
    client.copy_object(
        Bucket=settings.STORAGE_BUCKET,
        Key=final,
        CopySource={"Bucket": settings.STORAGE_BUCKET, "Key": upload["k"]},
    )
    client.delete_object(Bucket=settings.STORAGE_BUCKET, Key=upload["k"])
    return final


def discard(key: str) -> None:
    if key:
        s3_client().delete_object(Bucket=settings.STORAGE_BUCKET, Key=key)


def abort_stale_uploads(older_than: timedelta = timedelta(seconds=TICKET_MAX_AGE)) -> int:
    """Drop the parts of uploads nobody can resume any more: their tickets expired."""
    client = s3_client()
    cutoff = timezone.now() - older_than
    aborted = 0
    paginator = client.get_paginator("list_multipart_uploads")
    for page in paginator.paginate(Bucket=settings.STORAGE_BUCKET, Prefix=INCOMING_PREFIX):
        for upload in page.get("Uploads", []):
            if upload["Initiated"] >= cutoff:
                continue
            try:
                client.abort_multipart_upload(
                    Bucket=settings.STORAGE_BUCKET, Key=upload["Key"], UploadId=upload["UploadId"]
                )
            except ClientError as exc:
                if not _gone(exc):
                    raise
            aborted += 1
    return aborted


def playback_url(key: str, content_type: str) -> str:
    extension = key.rsplit(".", 1)[-1]
    return download_url(key, f"answer.{extension}", inline=True)


# What the `media` worker makes, next to the recording: answers/<company>/<id>/...
HLS_FOLDER = "hls"
MASTER_PLAYLIST = "master.m3u8"
THUMBNAIL = "thumbnail.jpg"
VOICE = "voice.m4a"
SPEECH = "speech.flac"
OUTPUT_TYPES = {
    ".m3u8": "application/vnd.apple.mpegurl",
    ".ts": "video/mp2t",
    ".jpg": "image/jpeg",
    ".m4a": "audio/mp4",
    ".flac": "audio/flac",
}
# How long a player has: playlists and segments, signed for a sitting.
STREAM_SECONDS = 2 * 60 * 60
STREAM_SALT = "answers.stream"
SEGMENT = re.compile(r"seg_\d{5}\.ts")


def derived_prefix(key: str) -> str:
    return key.rsplit(".", 1)[0] + "/"


def download(key: str, path: Path) -> None:
    s3_client().download_file(settings.STORAGE_BUCKET, key, str(path))


def upload_folder(folder: Path, prefix: str) -> None:
    client = s3_client()
    for path in sorted(folder.rglob("*")):
        if path.is_file():
            client.upload_file(
                str(path),
                settings.STORAGE_BUCKET,
                prefix + path.relative_to(folder).as_posix(),
                ExtraArgs={
                    "ContentType": OUTPUT_TYPES.get(path.suffix, "application/octet-stream")
                },
            )


def discard_derived(key: str) -> None:
    """Everything made of a recording, whatever the worker got to."""
    if not key:
        return
    client = s3_client()
    paginator = client.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=settings.STORAGE_BUCKET, Prefix=derived_prefix(key)):
        found = [{"Key": item["Key"]} for item in page.get("Contents", [])]
        if found:
            client.delete_objects(Bucket=settings.STORAGE_BUCKET, Delete={"Objects": found})


def derived_url(key: str, name: str) -> str:
    """A file made from the recording, to show or play, signed for a sitting."""
    return s3_client(public=True).generate_presigned_url(
        "get_object",
        Params={"Bucket": settings.STORAGE_BUCKET, "Key": derived_prefix(key) + name},
        ExpiresIn=STREAM_SECONDS,
    )


def stream_token(key: str) -> str:
    """Names a recording's HLS folder in a URL a player can open without a login:
    Safari's own player can't send one. Signed, and only good for a sitting."""
    return signing.dumps(derived_prefix(key), salt=STREAM_SALT)


def stream_prefix(token: str) -> str | None:
    try:
        prefix = signing.loads(token, salt=STREAM_SALT, max_age=STREAM_SECONDS)
    except signing.BadSignature:
        return None
    return prefix if isinstance(prefix, str) and prefix.startswith("answers/") else None


def playlist(prefix: str, rendition: str | None) -> str | None:
    """A playlist as the player gets it: the master as stored (its sizes are relative
    paths), a size's with each segment signed straight to storage."""
    folder = f"{prefix}{HLS_FOLDER}/"
    name = f"{folder}{rendition}/index.m3u8" if rendition else folder + MASTER_PLAYLIST
    try:
        body = s3_client().get_object(Bucket=settings.STORAGE_BUCKET, Key=name)["Body"].read()
    except ClientError:
        return None
    text = body.decode("utf-8")
    if rendition is None:
        return text
    public = s3_client(public=True)
    lines = []
    for line in text.splitlines():
        if SEGMENT.fullmatch(line.strip()):
            line = public.generate_presigned_url(
                "get_object",
                Params={"Bucket": settings.STORAGE_BUCKET, "Key": f"{folder}{rendition}/{line}"},
                ExpiresIn=STREAM_SECONDS,
            )
        lines.append(line)
    return "\n".join(lines) + "\n"
