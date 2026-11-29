import { CircleAlertIcon, EyeOffIcon } from "lucide-react"
import { useEffect, useRef, useState } from "react"
import { useTranslation } from "react-i18next"

import type { AnswersState } from "@/api/answers"
import { clockTime } from "@/lib/format"
import { cn } from "@/lib/utils"

type Answer = NonNullable<AnswersState["questions"][number]["answer"]>
type Transcript = NonNullable<Answer["transcript"]>

const REASONS = [
  "unreadable",
  "no_video",
  "no_audio",
  "too_long",
  "timeout",
  "storage",
  "error",
] as const
type Reason = (typeof REASONS)[number]

const reasonOf = (value: string): Reason =>
  REASONS.find((reason) => reason === value) ?? "error"

/**
 * A recorded answer, as the team sees it: HLS for video (two sizes, the player
 * picks), AAC for voice, and where it stands while the media worker prepares it;
 * then what was said, transcribed locally.
 */
export function AnswerMedia({
  answer,
  label,
}: {
  answer: Answer
  label: string
}) {
  if (!answer.media_status) return null
  return (
    <div className="flex flex-col gap-3">
      <Recording answer={answer} label={label} />
      {answer.transcript ? (
        <TranscriptView transcript={answer.transcript} />
      ) : null}
    </div>
  )
}

function Recording({ answer, label }: { answer: Answer; label: string }) {
  const { t } = useTranslation()
  const status = answer.media_status
  const video = answer.format === "video"

  // A face or a voice says who someone is: in a blind review, nothing to play.
  if (!answer.media_url) {
    return (
      <p className="flex items-center gap-2 text-sm text-muted-foreground">
        <EyeOffIcon aria-hidden="true" className="size-4 shrink-0" />
        {t("answers.media.hidden")}
      </p>
    )
  }

  if (status === "failed") {
    return (
      <div
        role="alert"
        className="flex flex-col gap-1.5 rounded-lg border border-destructive/30 bg-destructive/5 p-3 text-sm"
      >
        <p className="flex items-center gap-2 font-medium text-destructive">
          <CircleAlertIcon aria-hidden="true" className="size-4 shrink-0" />
          {t(video ? "answers.media.failedVideo" : "answers.media.failedAudio")}
        </p>
        <p className="text-pretty text-muted-foreground">
          {t(`answers.media.reason.${reasonOf(answer.media_reason)}`)}{" "}
          <a
            href={answer.media_url}
            target="_blank"
            rel="noreferrer"
            className="font-medium text-foreground underline-offset-4 hover:underline"
          >
            {t("answers.media.original")}
          </a>
        </p>
      </div>
    )
  }

  if (status !== "ready") {
    return (
      <div
        role="status"
        className={cn(
          "relative grid place-items-center overflow-hidden rounded-lg border bg-muted",
          video ? "aspect-video" : "h-12"
        )}
      >
        <span
          aria-hidden="true"
          className="absolute inset-0 animate-pulse bg-foreground/[0.03] motion-reduce:animate-none"
        />
        <span className="relative text-sm text-muted-foreground">
          {t(
            video
              ? "answers.media.preparingVideo"
              : "answers.media.preparingAudio"
          )}
        </span>
      </div>
    )
  }

  return (
    <figure className="flex flex-col gap-1.5">
      {video && answer.stream_url ? (
        <StreamPlayer
          key={answer.updated_at}
          src={answer.stream_url}
          poster={answer.thumbnail_url ?? undefined}
          label={label}
        />
      ) : answer.audio_url ? (
        <audio
          key={answer.updated_at}
          src={answer.audio_url}
          controls
          preload="metadata"
          aria-label={label}
          className="w-full"
        />
      ) : null}
      <figcaption className="font-mono text-xs text-faint-foreground tabular-nums">
        {clockTime(answer.duration_seconds)}
      </figcaption>
    </figure>
  )
}

/**
 * HLS through hls.js where the browser has Media Source Extensions (Chrome,
 * Firefox, Safari on the Mac), natively where it doesn't (older iPhones).
 * hls.js loads only when there's something to play. The source is kept from the
 * first render: a refetch signs new URLs, and the video mustn't start over.
 */
function StreamPlayer({
  src,
  poster,
  label,
}: {
  src: string
  poster?: string
  label: string
}) {
  const { t } = useTranslation()
  const video = useRef<HTMLVideoElement>(null)
  const [source] = useState(src)
  const [broken, setBroken] = useState(false)

  useEffect(() => {
    const element = video.current
    if (!element) return
    let cancelled = false
    let destroy = () => {}
    void import("hls.js").then(({ default: Hls }) => {
      if (cancelled) return
      if (Hls.isSupported()) {
        const hls = new Hls({ maxBufferLength: 30 })
        hls.on(Hls.Events.ERROR, (_, data) => {
          if (data.fatal) setBroken(true)
        })
        hls.loadSource(source)
        hls.attachMedia(element)
        destroy = () => hls.destroy()
      } else if (element.canPlayType("application/vnd.apple.mpegurl")) {
        element.src = source
      } else {
        setBroken(true)
      }
    })
    return () => {
      cancelled = true
      destroy()
    }
  }, [source])

  return (
    <div className="relative">
      <video
        ref={video}
        controls
        playsInline
        preload="metadata"
        poster={poster}
        aria-label={label}
        className="aspect-video w-full rounded-lg border bg-black"
      />
      {broken ? (
        <p
          role="alert"
          className="absolute inset-x-3 bottom-3 rounded-md bg-background/90 px-3 py-2 text-sm text-pretty"
        >
          {t("answers.media.playerError")}
        </p>
      ) : null}
    </div>
  )
}

/** "Spanish", in the reader's language, from the code Whisper gives. */
function languageName(code: string, locale: string): string {
  try {
    const name = new Intl.DisplayNames([locale], { type: "language" }).of(code)
    return name
      ? name.charAt(0).toLocaleUpperCase(locale) + name.slice(1)
      : code
  } catch {
    return code.toUpperCase()
  }
}

/**
 * What was said, by stretches with their time. Reading is faster than watching;
 * jumping from a word to its moment comes with the review player (#56).
 */
function TranscriptView({ transcript }: { transcript: Transcript }) {
  const { t, i18n } = useTranslation()

  if (transcript.status === "pending" || transcript.status === "processing") {
    return (
      <p role="status" className="text-sm text-muted-foreground">
        {t("answers.transcript.working")}
      </p>
    )
  }
  if (transcript.status === "failed") {
    return (
      <p className="flex items-center gap-2 text-sm text-muted-foreground">
        <CircleAlertIcon aria-hidden="true" className="size-4 shrink-0" />
        {t("answers.transcript.failed")}
      </p>
    )
  }

  return (
    <section
      aria-label={t("answers.transcript.title")}
      className="flex flex-col gap-2 rounded-lg border bg-card p-3"
    >
      <h4 className="flex items-center gap-2 text-xs font-medium text-muted-foreground">
        {t("answers.transcript.title")}
        {transcript.language ? (
          <span className="font-normal text-faint-foreground">
            · {languageName(transcript.language, i18n.language)}
          </span>
        ) : null}
      </h4>
      {transcript.segments.length === 0 ? (
        <p className="text-sm text-muted-foreground">
          {t("answers.transcript.empty")}
        </p>
      ) : (
        <ol className="flex max-h-72 flex-col gap-1.5 overflow-y-auto pr-1">
          {transcript.segments.map((segment) => (
            <li
              key={segment.start}
              className="grid grid-cols-[2.75rem_1fr] gap-2 text-sm/relaxed"
            >
              <span className="pt-0.5 font-mono text-xs text-faint-foreground tabular-nums">
                {clockTime(segment.start)}
              </span>
              <span className="text-pretty">{segment.text}</span>
            </li>
          ))}
        </ol>
      )}
    </section>
  )
}
