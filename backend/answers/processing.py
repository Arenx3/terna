"""What FFmpeg makes of a recording, once, on the `media` worker: HLS in two sizes and a
thumbnail for video, an AAC file for voice (every browser plays both), and mono 16 kHz
audio for the transcription. Everything happens in a folder the caller cleans up."""

import json
import math
import subprocess
from dataclasses import dataclass
from pathlib import Path

# Lower priority than the API and the database sharing the machine.
NICE = ["nice", "-n", "10"]
FFMPEG = [*NICE, "ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y"]
FFPROBE = ["ffprobe", "-v", "error", "-of", "json"]
# HLS renditions: height and video bitrate cap (kbit/s). Webcams top out around 720p.
RENDITIONS = ((360, 800), (720, 2500))
AUDIO_KBPS = 96
SEGMENT_SECONDS = 6
FRAME_RATE = 30
PROBE_SECONDS = 60


class ProcessingError(Exception):
    """The recording can't be turned into something to watch: `reason` says why."""

    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(detail or reason)
        self.reason = reason
        self.detail = detail


@dataclass(frozen=True)
class Probe:
    duration: float
    width: int
    height: int
    has_audio: bool

    @property
    def has_video(self) -> bool:
        return self.height > 0


@dataclass(frozen=True)
class Rendition:
    width: int
    height: int
    kbps: int

    @property
    def name(self) -> str:
        return f"{self.height}p"


def _run(command: list[str], timeout: float) -> str:
    """Run FFmpeg or FFprobe; a failure says what it complained about."""
    try:
        done = subprocess.run(  # noqa: S603 (fixed binaries, paths we made)
            command, capture_output=True, text=True, timeout=timeout, check=False
        )
    except subprocess.TimeoutExpired as exc:
        raise ProcessingError("timeout", f"{command[len(NICE)]} took over {timeout:.0f} s") from exc
    if done.returncode != 0:
        lines = (done.stderr or "").strip().splitlines()
        raise ProcessingError("unreadable", lines[-1][:300] if lines else "FFmpeg failed")
    return done.stdout


def _last_packet_end(path: Path, stream: int) -> float:
    """The real length, from the packets: browsers' WebM files don't state it."""
    out = _run(
        [
            *FFPROBE,
            "-select_streams",
            str(stream),
            "-show_entries",
            "packet=pts_time,duration_time",
            str(path),
        ],
        PROBE_SECONDS,
    )
    end = 0.0
    for packet in json.loads(out or "{}").get("packets", []):
        try:
            start = float(packet.get("pts_time", "nan"))
        except ValueError:
            continue
        if math.isnan(start):
            continue
        try:
            length = float(packet.get("duration_time", 0) or 0)
        except ValueError:
            length = 0.0
        end = max(end, start + length)
    return end


def probe(path: Path) -> Probe:
    """What the file really holds, whatever it was sent as."""
    out = _run(
        [
            *FFPROBE,
            "-show_entries",
            "format=duration:stream=index,codec_type,width,height",
            str(path),
        ],
        PROBE_SECONDS,
    )
    info = json.loads(out or "{}")
    streams = info.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if video is None and audio is None:
        raise ProcessingError("unreadable", "No audio or video in the file")
    try:
        duration = float(info.get("format", {}).get("duration", "nan"))
    except ValueError:
        duration = math.nan
    if math.isnan(duration) or duration <= 0:
        duration = _last_packet_end(path, (video or audio)["index"])
    if duration <= 0:
        raise ProcessingError("unreadable", "The file has no length")
    return Probe(
        duration=duration,
        width=int(video.get("width") or 0) if video else 0,
        height=int(video.get("height") or 0) if video else 0,
        has_audio=audio is not None,
    )


def _even(value: float) -> int:
    return max(2, round(value / 2) * 2)


def renditions(source: Probe) -> list[Rendition]:
    """Two sizes, never larger than the camera: a small camera gets one."""
    heights: dict[int, int] = {}
    for height, kbps in RENDITIONS:
        fitted = _even(min(height, source.height))
        heights.setdefault(fitted, kbps)
    return [
        Rendition(width=_even(source.width * height / source.height), height=height, kbps=kbps)
        for height, kbps in sorted(heights.items())
    ]


def hls(source: Path, out: Path, info: Probe, timeout: float) -> list[Rendition]:
    """One decode, every size: H.264 and AAC in 6 s MPEG-TS segments, plus the master
    playlist that lets the player pick a size."""
    sizes = renditions(info)
    labels = [f"v{r.height}" for r in sizes]
    split = f"split={len(sizes)}" + "".join(f"[s{i}]" for i in range(len(sizes)))
    scales = ";".join(
        f"[s{i}]scale={r.width}:{r.height},setsar=1[{labels[i]}]" for i, r in enumerate(sizes)
    )
    command = [
        *FFMPEG,
        "-i",
        str(source),
        "-filter_complex",
        f"[0:v:0]fps={FRAME_RATE},format=yuv420p,{split};{scales}",
    ]
    for label, rendition in zip(labels, sizes, strict=True):
        folder = out / rendition.name
        folder.mkdir(parents=True)
        command += ["-map", f"[{label}]"]
        if info.has_audio:
            command += ["-map", "0:a:0", "-c:a", "aac", "-b:a", f"{AUDIO_KBPS}k", "-ac", "1"]
        command += [
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-profile:v",
            "main",
            "-crf",
            "23",
            "-maxrate",
            f"{rendition.kbps}k",
            "-bufsize",
            f"{rendition.kbps * 2}k",
            "-g",
            str(FRAME_RATE * 2),
            "-keyint_min",
            str(FRAME_RATE * 2),
            "-sc_threshold",
            "0",
            "-f",
            "hls",
            "-hls_time",
            str(SEGMENT_SECONDS),
            "-hls_playlist_type",
            "vod",
            "-hls_segment_filename",
            str(folder / "seg_%05d.ts"),
            str(folder / "index.m3u8"),
        ]
    _run(command, timeout)
    master = ["#EXTM3U", "#EXT-X-VERSION:3"]
    for rendition in sizes:
        bandwidth = (rendition.kbps + (AUDIO_KBPS if info.has_audio else 0)) * 1000
        master += [
            f"#EXT-X-STREAM-INF:BANDWIDTH={bandwidth},"
            f"RESOLUTION={rendition.width}x{rendition.height}",
            f"{rendition.name}/index.m3u8",
        ]
    (out / "master.m3u8").write_text("\n".join(master) + "\n", encoding="utf-8")
    return sizes


def thumbnail(source: Path, out: Path, info: Probe, timeout: float) -> None:
    """A frame from the first seconds, 360 px high, for the player before it plays."""
    at = min(1.0, info.duration / 2)
    _run(
        [
            *FFMPEG,
            "-i",
            str(source),
            "-ss",
            f"{at:.2f}",
            "-frames:v",
            "1",
            "-vf",
            "scale=-2:360",
            "-q:v",
            "4",
            str(out),
        ],
        timeout,
    )


def playable_audio(source: Path, out: Path, timeout: float) -> None:
    """A voice answer as AAC in MP4: Safari doesn't play every browser's WebM or Ogg."""
    _run(
        [
            *FFMPEG,
            "-i",
            str(source),
            "-vn",
            "-map",
            "0:a:0",
            "-c:a",
            "aac",
            "-b:a",
            f"{AUDIO_KBPS}k",
            "-ac",
            "1",
            "-movflags",
            "+faststart",
            str(out),
        ],
        timeout,
    )


def speech(source: Path, out: Path, timeout: float) -> None:
    """Mono 16 kHz, lossless: what the transcription model listens to."""
    _run(
        [
            *FFMPEG,
            "-i",
            str(source),
            "-vn",
            "-map",
            "0:a:0",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-c:a",
            "flac",
            str(out),
        ],
        timeout,
    )
