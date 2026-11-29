import { CircleIcon, MicIcon, RotateCcwIcon, SquareIcon } from "lucide-react"
import { useEffect, useEffectEvent, useRef, useState } from "react"
import { useTranslation } from "react-i18next"

import { Button } from "@/components/ui/button"
import { clockTime as clock } from "@/lib/format"
import { cn } from "@/lib/utils"

type Format = "audio" | "video"
type Phase =
  "asking" | "ready" | "preparing" | "recording" | "recorded" | "error"
type Problem = "permission" | "device" | "unsupported"

export type Recording = { blob: Blob; format: Format; seconds: number }

/** What this browser records in, best first (WebM in Chrome and Firefox, MP4 in Safari). */
const MIME_TYPES: Record<Format, string[]> = {
  video: [
    "video/webm;codecs=vp9,opus",
    "video/webm;codecs=vp8,opus",
    "video/webm",
    "video/mp4",
  ],
  audio: [
    "audio/webm;codecs=opus",
    "audio/webm",
    "audio/ogg;codecs=opus",
    "audio/mp4",
  ],
}

function mimeTypeFor(format: Format): string | null {
  if (typeof MediaRecorder === "undefined") return null
  return (
    MIME_TYPES[format].find((type) => MediaRecorder.isTypeSupported(type)) ??
    null
  )
}

/**
 * Record one answer: check the camera and microphone, take the preparation time,
 * record up to the limit, watch it back, and keep it or record again. A take
 * counts once it starts (`onTake`), so `takesLeft` comes from the server.
 */
export function Recorder({
  format,
  prepSeconds,
  maxSeconds,
  takesLeft,
  saving,
  onTake,
  onSave,
}: {
  format: Format
  prepSeconds: number
  maxSeconds: number
  takesLeft: number
  saving: boolean
  onTake: () => Promise<unknown>
  onSave: (recording: Recording) => void
}) {
  const { t } = useTranslation()
  const [phase, setPhase] = useState<Phase>("asking")
  const [problem, setProblem] = useState<Problem | null>(null)
  const [countdown, setCountdown] = useState(prepSeconds)
  const [elapsed, setElapsed] = useState(0)
  const [recording, setRecording] = useState<Recording | null>(null)
  const [preview, setPreview] = useState<string | null>(null)
  const [announcement, setAnnouncement] = useState("")
  const [starting, setStarting] = useState(false)
  const stream = useRef<MediaStream | null>(null)
  const live = useRef<HTMLVideoElement>(null)
  const recorder = useRef<MediaRecorder | null>(null)
  const startedAt = useRef(0)
  // The microphone meter moves every frame: drawn straight to the DOM, not through
  // state, so the page doesn't render 60 times a second (and the timers keep time).
  const meter = useRef<HTMLSpanElement>(null)

  // Whether this browser can record at all; checked once, before asking for anything.
  const supported =
    Boolean(mimeTypeFor(format)) &&
    Boolean(navigator.mediaDevices?.getUserMedia)

  // Ask for the camera and microphone once, and show what they pick up.
  useEffect(() => {
    let cancelled = false
    let frame = 0
    let context: AudioContext | null = null
    if (!supported) return
    navigator.mediaDevices
      .getUserMedia({
        audio: true,
        video:
          format === "video"
            ? { facingMode: "user", width: { ideal: 1280 } }
            : false,
      })
      .then((media) => {
        if (cancelled) {
          media.getTracks().forEach((track) => track.stop())
          return
        }
        stream.current = media
        if (live.current) live.current.srcObject = media
        context = new AudioContext()
        const analyser = context.createAnalyser()
        analyser.fftSize = 256
        context.createMediaStreamSource(media).connect(analyser)
        const samples = new Uint8Array(analyser.frequencyBinCount)
        const tick = () => {
          analyser.getByteTimeDomainData(samples)
          let peak = 0
          for (const value of samples)
            peak = Math.max(peak, Math.abs(value - 128))
          meter.current?.style.setProperty(
            "transform",
            `scaleX(${Math.min(1, peak / 64)})`
          )
          frame = requestAnimationFrame(tick)
        }
        tick()
        setPhase("ready")
      })
      .catch((error: DOMException) => {
        if (cancelled) return
        setProblem(error.name === "NotAllowedError" ? "permission" : "device")
        setPhase("error")
      })
    return () => {
      cancelled = true
      cancelAnimationFrame(frame)
      void context?.close()
      stream.current?.getTracks().forEach((track) => track.stop())
    }
  }, [format, supported])

  useEffect(
    () => () => {
      if (preview) URL.revokeObjectURL(preview)
    },
    [preview]
  )

  // The live view comes back after watching a take: point it at the camera again.
  useEffect(() => {
    if (
      live.current &&
      stream.current &&
      live.current.srcObject !== stream.current
    ) {
      live.current.srcObject = stream.current
    }
  }, [phase])

  // A take in progress, or recorded and not saved yet, is lost on leaving: ask first.
  useEffect(() => {
    if (phase !== "preparing" && phase !== "recording" && phase !== "recorded")
      return
    const warn = (event: BeforeUnloadEvent) => event.preventDefault()
    window.addEventListener("beforeunload", warn)
    return () => window.removeEventListener("beforeunload", warn)
  }, [phase])

  // The preparation countdown, then recording starts by itself.
  const countdownEnded = useEffectEvent(() => begin())
  useEffect(() => {
    if (phase !== "preparing") return
    if (countdown <= 0) {
      countdownEnded()
      return
    }
    const timer = window.setTimeout(
      () => setCountdown((value) => value - 1),
      1000
    )
    return () => window.clearTimeout(timer)
  }, [phase, countdown])

  // The recording clock; it stops at the limit.
  const tick = useEffectEvent(() => {
    const seconds = (performance.now() - startedAt.current) / 1000
    setElapsed(seconds)
    if (maxSeconds - Math.floor(seconds) === 10)
      setAnnouncement(t("respond.recorder.tenLeft"))
    if (seconds >= maxSeconds) finish()
  })
  useEffect(() => {
    if (phase !== "recording") return
    const timer = window.setInterval(tick, 250)
    return () => window.clearInterval(timer)
  }, [phase])

  async function prepare() {
    setStarting(true)
    try {
      await onTake()
    } catch {
      return // the page says why
    } finally {
      setStarting(false)
    }
    setCountdown(prepSeconds)
    setPhase("preparing")
    if (prepSeconds > 0)
      setAnnouncement(t("respond.recorder.preparing", { seconds: prepSeconds }))
  }

  function begin() {
    const media = stream.current
    const mime = mimeTypeFor(format)
    if (!media || !mime) return
    const chunks: Blob[] = []
    const next = new MediaRecorder(media, { mimeType: mime })
    next.ondataavailable = (event) => {
      if (event.data.size) chunks.push(event.data)
    }
    next.onstop = () => {
      const seconds = (performance.now() - startedAt.current) / 1000
      const blob = new Blob(chunks, { type: mime })
      setRecording({ blob, format, seconds })
      setPreview(URL.createObjectURL(blob))
      setPhase("recorded")
      setAnnouncement(t("respond.recorder.done", { time: clock(seconds) }))
    }
    recorder.current = next
    startedAt.current = performance.now()
    setElapsed(0)
    next.start(1000)
    setPhase("recording")
    setAnnouncement(
      t("respond.recorder.recording", { time: clock(maxSeconds) })
    )
  }

  function finish() {
    if (recorder.current?.state === "recording") recorder.current.stop()
  }

  function again() {
    setRecording(null)
    setPreview(null)
    setPhase("ready")
  }

  const left = takesLeft

  if (!supported || phase === "error") {
    return (
      <p
        role="alert"
        className="rounded-lg border border-dashed p-4 text-sm text-pretty text-muted-foreground"
      >
        {t(
          `respond.recorder.problem.${supported ? (problem ?? "device") : "unsupported"}`
        )}
      </p>
    )
  }

  return (
    <div className="flex flex-col gap-4">
      <p role="status" aria-live="polite" className="sr-only">
        {announcement}
      </p>
      <div
        className={cn(
          "relative overflow-hidden rounded-xl border bg-muted",
          format === "video"
            ? "aspect-video"
            : "flex h-28 items-center justify-center"
        )}
      >
        {phase === "recorded" && preview ? (
          format === "video" ? (
            <video
              src={preview}
              controls
              playsInline
              className="size-full object-cover"
            />
          ) : (
            <audio src={preview} controls className="w-4/5" />
          )
        ) : format === "video" ? (
          <video
            ref={live}
            autoPlay
            muted
            playsInline
            aria-label={t("respond.recorder.camera")}
            className="size-full -scale-x-100 object-cover"
          />
        ) : (
          <MicIcon
            aria-hidden="true"
            className="size-8 text-faint-foreground"
          />
        )}
        {phase === "preparing" ? (
          <div className="absolute inset-0 grid place-items-center bg-background/70 backdrop-blur-sm">
            <span className="font-heading text-5xl font-semibold tabular-nums">
              {countdown}
            </span>
          </div>
        ) : null}
        {phase === "recording" ? (
          <span className="absolute top-3 left-3 flex items-center gap-1.5 rounded-md bg-background/80 px-2 py-1 font-mono text-xs tabular-nums">
            <CircleIcon
              aria-hidden="true"
              className="size-2.5 fill-destructive text-destructive"
            />
            {t("respond.recorder.clock", {
              elapsed: clock(elapsed),
              max: clock(maxSeconds),
            })}
          </span>
        ) : null}
      </div>

      {phase === "ready" || phase === "asking" ? (
        <div className="flex items-center gap-2 text-xs text-muted-foreground">
          <MicIcon aria-hidden="true" className="size-3.5" />
          <span className="sr-only">{t("respond.recorder.level")}</span>
          <span
            className="h-1.5 w-32 overflow-hidden rounded-full bg-foreground/10"
            aria-hidden="true"
          >
            <span
              ref={meter}
              className="block h-full origin-left rounded-full bg-primary"
              style={{ transform: "scaleX(0)" }}
            />
          </span>
          {phase === "asking"
            ? t("respond.recorder.asking")
            : t("respond.recorder.levelHint")}
        </div>
      ) : null}

      <div className="flex flex-wrap items-center gap-2">
        {phase === "ready" && left <= 0 ? (
          <p className="text-sm text-muted-foreground">
            {t("respond.recorder.noneLeft")}
          </p>
        ) : null}
        {phase === "ready" && left > 0 ? (
          <>
            <Button onClick={() => void prepare()} disabled={starting}>
              <CircleIcon data-icon="inline-start" aria-hidden="true" />
              {prepSeconds > 0
                ? t("respond.recorder.prepare")
                : t("respond.recorder.start")}
            </Button>
            <span className="text-xs text-muted-foreground">
              {t("respond.recorder.limits", {
                time: clock(maxSeconds),
                count: left,
              })}
            </span>
          </>
        ) : null}
        {phase === "preparing" ? (
          <Button variant="outline" onClick={() => setCountdown(0)}>
            {t("respond.recorder.startNow")}
          </Button>
        ) : null}
        {phase === "recording" ? (
          <Button variant="outline" onClick={finish}>
            <SquareIcon data-icon="inline-start" aria-hidden="true" />
            {t("respond.recorder.stop")}
          </Button>
        ) : null}
        {phase === "recorded" && recording ? (
          <>
            <Button disabled={saving} onClick={() => onSave(recording)}>
              {t("respond.recorder.keep")}
            </Button>
            {left > 0 ? (
              <Button variant="outline" disabled={saving} onClick={again}>
                <RotateCcwIcon data-icon="inline-start" aria-hidden="true" />
                {t("respond.recorder.again", { count: left })}
              </Button>
            ) : null}
          </>
        ) : null}
      </div>
    </div>
  )
}
