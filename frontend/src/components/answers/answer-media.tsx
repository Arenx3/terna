import { useMutation } from "@tanstack/react-query"
import {
  CheckIcon,
  CircleAlertIcon,
  CopyIcon,
  EyeOffIcon,
  LinkIcon,
  ScissorsIcon,
} from "lucide-react"
import {
  Fragment,
  memo,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
  type KeyboardEvent,
  type MouseEvent,
  type RefObject,
} from "react"
import { useTranslation } from "react-i18next"

import {
  CLIP_DAYS,
  createClip,
  type AnswersState,
  type ClipDays,
} from "@/api/answers"
import { errorMessage } from "@/api/errors"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Kbd } from "@/components/ui/kbd"
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group"
import { clockTime, shortDate } from "@/lib/format"
import { cn } from "@/lib/utils"

type Answer = NonNullable<AnswersState["questions"][number]["answer"]>
type Transcript = NonNullable<Answer["transcript"]>
type Segment = Transcript["segments"][number]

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
 * A recorded answer, as the team reviews it: HLS for video (two sizes, the
 * player picks), AAC for voice, and where it stands while the media worker
 * prepares it; then what was said, following the player. A click on a word
 * plays from there; J, K and L skip and pause from anywhere in the answer.
 *
 * `startAt` opens it at a moment (a search result). `range` plays only a
 * stretch (a shared clip). `share` lets the reviewer share a stretch as a clip.
 */
export function AnswerMedia({
  answer,
  label,
  startAt,
  range,
  share,
}: {
  answer: Answer
  label: string
  startAt?: number
  range?: Stretch
  share?: ShareTarget
}) {
  const [media, setMedia] = useState<HTMLMediaElement | null>(null)
  useOnePlaying(media)
  // From a search, it plays at once; a clip waits for its viewer.
  useOpenAt(media, range ? range.start : startAt, !range)
  useKeepWithin(media, range)
  if (!answer.media_status) return null

  return (
    // Focusable without a stop of its own: a click on the transcript keeps the
    // shortcuts working.
    <div
      tabIndex={-1}
      onKeyDown={media ? (event) => shortcut(event, media) : undefined}
      className="flex flex-col gap-3 outline-none"
    >
      <Recording
        answer={answer}
        label={label}
        media={media}
        onMedia={setMedia}
      />
      {answer.transcript ? (
        <TranscriptView
          transcript={answer.transcript}
          media={media}
          marked={startAt}
          range={range}
          share={answer.media_status === "ready" ? share : undefined}
        />
      ) : null}
    </div>
  )
}

export interface Stretch {
  start: number
  end: number
}

export interface ShareTarget {
  applicationId: number
  questionId: number
}

/** Once the recording can seek, go to `seconds` (and play from there). */
function useOpenAt(
  media: HTMLMediaElement | null,
  seconds: number | undefined,
  autoplay: boolean
) {
  useEffect(() => {
    if (!media || seconds === undefined) return
    const go = () =>
      autoplay ? playFrom(media, seconds) : seek(media, seconds)
    if (media.readyState >= HTMLMediaElement.HAVE_METADATA) go()
    else media.addEventListener("loadedmetadata", go, { once: true })
    return () => media.removeEventListener("loadedmetadata", go)
  }, [media, seconds, autoplay])
}

/** A clip plays its stretch only: it stops at the end, and starts over from there. */
function useKeepWithin(media: HTMLMediaElement | null, range?: Stretch) {
  const start = range?.start
  const end = range?.end
  useEffect(() => {
    if (!media || start === undefined || end === undefined) return
    const stop = () => {
      if (media.currentTime >= end) {
        media.pause()
        media.currentTime = end
      }
    }
    const restart = () => {
      if (media.currentTime >= end - 0.05 || media.currentTime < start) {
        media.currentTime = start
      }
    }
    media.addEventListener("timeupdate", stop)
    media.addEventListener("play", restart)
    return () => {
      media.removeEventListener("timeupdate", stop)
      media.removeEventListener("play", restart)
    }
  }, [media, start, end])
}

function Recording({
  answer,
  label,
  media,
  onMedia,
}: {
  answer: Answer
  label: string
  media: HTMLMediaElement | null
  onMedia: (element: HTMLMediaElement | null) => void
}) {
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
    <figure className="flex flex-col gap-2">
      {video && answer.stream_url ? (
        <StreamPlayer
          key={answer.updated_at}
          src={answer.stream_url}
          poster={answer.thumbnail_url ?? undefined}
          label={label}
          onMedia={onMedia}
        />
      ) : answer.audio_url ? (
        <audio
          key={answer.updated_at}
          ref={onMedia}
          src={answer.audio_url}
          controls
          controlsList="nodownload noplaybackrate"
          onContextMenu={(event) => event.preventDefault()}
          preload="metadata"
          aria-label={label}
          className="w-full"
        />
      ) : null}
      <figcaption className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
        <span className="font-mono text-xs text-faint-foreground tabular-nums">
          {clockTime(answer.duration_seconds)}
        </span>
        {media ? <PlaybackControls media={media} /> : null}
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
  onMedia,
}: {
  src: string
  poster?: string
  label: string
  onMedia: (element: HTMLMediaElement | null) => void
}) {
  const { t } = useTranslation()
  const video = useRef<HTMLVideoElement>(null)
  const [source] = useState(src)
  const [broken, setBroken] = useState(false)
  const attach = useCallback(
    (element: HTMLVideoElement | null) => {
      video.current = element
      onMedia(element)
    },
    [onMedia]
  )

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
        ref={attach}
        controls
        controlsList="nodownload noplaybackrate"
        onContextMenu={(event) => event.preventDefault()}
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

/* Playing one answer pauses the others: one voice at a time. */
const players = new Set<HTMLMediaElement>()

function useOnePlaying(media: HTMLMediaElement | null) {
  useEffect(() => {
    if (!media) return
    const pauseOthers = () => {
      for (const other of players) if (other !== media) other.pause()
    }
    players.add(media)
    media.addEventListener("play", pauseOthers)
    return () => {
      players.delete(media)
      media.removeEventListener("play", pauseOthers)
    }
  }, [media])
}

function play(media: HTMLMediaElement) {
  // A refused play (no gesture, gone source) leaves the player as it was.
  media.play().catch(() => {})
}

function seek(media: HTMLMediaElement, seconds: number) {
  media.currentTime = seconds
}

function playFrom(media: HTMLMediaElement, seconds: number) {
  seek(media, seconds)
  if (media.paused) play(media)
}

function skip(media: HTMLMediaElement, by: number) {
  const end = Number.isFinite(media.duration) ? media.duration : Infinity
  media.currentTime = Math.min(Math.max(0, media.currentTime + by), end)
}

/** K plays and pauses, J and L go 5 s back and ahead, as in most players. */
const KEYS = { toggle: "k", back: "j", ahead: "l" } as const

function shortcut(event: KeyboardEvent<HTMLElement>, media: HTMLMediaElement) {
  if (event.defaultPrevented || event.altKey || event.ctrlKey || event.metaKey)
    return
  const target = event.target as HTMLElement
  if (target.closest("input, textarea, select, [contenteditable]")) return
  switch (event.key.toLowerCase()) {
    case KEYS.toggle:
      if (media.paused) play(media)
      else media.pause()
      break
    case KEYS.back:
      skip(media, -5)
      break
    case KEYS.ahead:
      skip(media, 5)
      break
    default:
      return
  }
  event.preventDefault()
}

/*
 * The reviewer's speed, the same for every answer and kept between visits.
 * The browser's own speed menu is hidden: one place to set it.
 */
const RATES = [1, 1.25, 1.5, 2] as const
const RATE_KEY = "terna.playback-rate"
const rateListeners = new Set<() => void>()

function readRate(): number {
  try {
    const stored = Number(localStorage.getItem(RATE_KEY))
    return RATES.find((rate) => rate === stored) ?? 1
  } catch {
    return 1
  }
}

function writeRate(rate: number) {
  try {
    localStorage.setItem(RATE_KEY, String(rate))
  } catch {
    // Private mode: the speed lasts for this page.
  }
  for (const listener of rateListeners) listener()
}

function subscribeRate(listener: () => void) {
  rateListeners.add(listener)
  return () => {
    rateListeners.delete(listener)
  }
}

function setRate(media: HTMLMediaElement, rate: number) {
  // The default too: loading a source resets the speed to it.
  media.defaultPlaybackRate = rate
  media.playbackRate = rate
}

function PlaybackControls({ media }: { media: HTMLMediaElement }) {
  const { t, i18n } = useTranslation()
  const rate = useSyncExternalStore(subscribeRate, readRate)
  const number = new Intl.NumberFormat(i18n.language)

  useEffect(() => setRate(media, rate), [media, rate])

  return (
    <div className="flex flex-wrap items-center justify-end gap-x-4 gap-y-2">
      {/* Shortcuts are for a keyboard and a pointer, and room to say them. */}
      <p className="hidden items-center gap-1.5 text-xs whitespace-nowrap text-faint-foreground sm:pointer-fine:flex">
        <span className="sr-only">{t("answers.playback.shortcuts")}</span>
        <Kbd>{KEYS.toggle.toUpperCase()}</Kbd>
        <span>{t("answers.playback.playPause")}</span>
        <span aria-hidden="true" className="px-0.5">
          ·
        </span>
        <Kbd>{KEYS.back.toUpperCase()}</Kbd>
        <Kbd>{KEYS.ahead.toUpperCase()}</Kbd>
        <span>{t("answers.playback.skip")}</span>
      </p>
      <ToggleGroup
        value={[String(rate)]}
        onValueChange={(next) => {
          if (next[0]) writeRate(Number(next[0]))
        }}
        aria-label={t("answers.playback.speed")}
        variant="outline"
        size="sm"
        spacing={0}
      >
        {RATES.map((option) => (
          <ToggleGroupItem
            key={option}
            value={String(option)}
            className="h-8 px-2 font-mono text-xs text-muted-foreground tabular-nums data-pressed:bg-secondary data-pressed:text-foreground"
          >
            {`${number.format(option)}×`}
          </ToggleGroupItem>
        ))}
      </ToggleGroup>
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
 * What was said, by stretches with their time. Reading is faster than watching:
 * the reviewer reads ahead, and jumps to the moment that matters.
 */
function TranscriptView({
  transcript,
  media,
  marked,
  range,
  share,
}: {
  transcript: Transcript
  media: HTMLMediaElement | null
  marked?: number
  range?: Stretch
  share?: ShareTarget
}) {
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
        <Lines
          segments={transcript.segments}
          media={media}
          marked={marked}
          range={range}
          share={share}
        />
      )}
    </section>
  )
}

/** Every word in one line of times, to find the one being heard. */
interface Timeline {
  starts: number[]
  ends: number[]
  segmentOf: number[]
  firstOf: number[]
}

function timelineOf(segments: Segment[]): Timeline {
  const timeline: Timeline = {
    starts: [],
    ends: [],
    segmentOf: [],
    firstOf: [],
  }
  segments.forEach((segment, index) => {
    timeline.firstOf.push(timeline.starts.length)
    for (const word of segment.words) {
      timeline.starts.push(word.start)
      timeline.ends.push(word.end)
      timeline.segmentOf.push(index)
    }
  })
  return timeline
}

/** The word being heard: the last one started, unless a long silence followed. */
function wordAt(timeline: Timeline, seconds: number): number {
  let low = 0
  let high = timeline.starts.length - 1
  let found = -1
  while (low <= high) {
    const middle = (low + high) >> 1
    if (timeline.starts[middle] <= seconds) {
      found = middle
      low = middle + 1
    } else {
      high = middle - 1
    }
  }
  return found >= 0 && seconds <= timeline.ends[found] + 1 ? found : -1
}

/**
 * Follows the player frame by frame while it plays, and on every seek while it
 * doesn't. Renders only when the word changes.
 */
function useActiveWord(
  media: HTMLMediaElement | null,
  timeline: Timeline
): number {
  const [active, setActive] = useState(-1)

  useEffect(() => {
    if (!media || timeline.starts.length === 0) return
    let frame = 0
    const update = () => {
      // Nothing is heard before it first plays.
      const fresh = media.paused && media.currentTime === 0
      setActive(fresh ? -1 : wordAt(timeline, media.currentTime))
    }
    const loop = () => {
      update()
      frame = requestAnimationFrame(loop)
    }
    const start = () => {
      cancelAnimationFrame(frame)
      frame = requestAnimationFrame(loop)
    }
    const stop = () => {
      cancelAnimationFrame(frame)
      update()
    }
    media.addEventListener("play", start)
    media.addEventListener("pause", stop)
    media.addEventListener("ended", stop)
    media.addEventListener("seeked", update)
    if (media.paused) update()
    else start()
    return () => {
      cancelAnimationFrame(frame)
      media.removeEventListener("play", start)
      media.removeEventListener("pause", stop)
      media.removeEventListener("ended", stop)
      media.removeEventListener("seeked", update)
    }
  }, [media, timeline])

  // Without a player (a blind review) or words, nothing to follow.
  return media && timeline.starts.length > 0 ? active : -1
}

/**
 * Keeps the current line in view, unless the reviewer just scrolled to read
 * elsewhere.
 */
function useFollow(list: RefObject<HTMLOListElement | null>, segment: number) {
  const touched = useRef(0)

  useEffect(() => {
    const element = list.current
    if (!element) return
    const mark = () => {
      touched.current = Date.now()
    }
    element.addEventListener("wheel", mark, { passive: true })
    element.addEventListener("touchmove", mark, { passive: true })
    return () => {
      element.removeEventListener("wheel", mark)
      element.removeEventListener("touchmove", mark)
    }
  }, [list])

  useEffect(() => {
    const element = list.current
    if (!element || segment < 0) return
    if (Date.now() - touched.current < 4000) return
    const row = element.children[segment]
    if (!(row instanceof HTMLElement)) return
    const top = row.offsetTop
    const bottom = top + row.offsetHeight
    const visible =
      top >= element.scrollTop &&
      bottom <= element.scrollTop + element.clientHeight
    if (visible) return
    const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches
    element.scrollTo({ top: top - 4, behavior: still ? "auto" : "smooth" })
  }, [list, segment])
}

/**
 * The stretch of speech the reviewer selected in the transcript, from the first
 * word (or line) touched to the last. Kept when the selection goes away, so the
 * controls beside it can be used; replaced by the next selection.
 */
function useSelectedStretch(list: RefObject<HTMLOListElement | null>) {
  const [stretch, setStretch] = useState<Stretch | null>(null)

  useEffect(() => {
    const read = () => {
      const element = list.current
      const selection = document.getSelection()
      if (!element || !selection || selection.isCollapsed) return
      if (selection.rangeCount === 0) return
      const range = selection.getRangeAt(0)
      if (!element.contains(range.commonAncestorContainer)) return
      const pieces = [
        ...element.querySelectorAll<HTMLElement>("[data-from]"),
      ].filter((piece) => range.intersectsNode(piece))
      if (pieces.length === 0) return
      setStretch({
        start: Math.min(...pieces.map((piece) => Number(piece.dataset.from))),
        end: Math.max(...pieces.map((piece) => Number(piece.dataset.to))),
      })
    }
    document.addEventListener("selectionchange", read)
    return () => document.removeEventListener("selectionchange", read)
  }, [list])

  return [stretch, () => setStretch(null)] as const
}

/** The line that holds a moment, for a transcript with no player to follow. */
function lineAt(segments: Segment[], seconds?: number): number {
  if (seconds === undefined) return -1
  return segments.findIndex(
    (segment) => seconds >= segment.start && seconds < segment.end + 0.5
  )
}

function Lines({
  segments,
  media,
  marked,
  range,
  share,
}: {
  segments: Segment[]
  media: HTMLMediaElement | null
  marked?: number
  range?: Stretch
  share?: ShareTarget
}) {
  const list = useRef<HTMLOListElement>(null)
  const timeline = useMemo(() => timelineOf(segments), [segments])
  const active = useActiveWord(media, timeline)
  const current =
    active >= 0
      ? timeline.segmentOf[active]
      : media
        ? -1
        : lineAt(segments, marked)
  useFollow(list, current)
  const [selected, clearSelected] = useSelectedStretch(list)

  // One listener for every word and time: a word plays from where it was said,
  // unless the reviewer is selecting a quote.
  const jump = (event: MouseEvent<HTMLOListElement>) => {
    if (!media) return
    const target = (event.target as HTMLElement).closest<HTMLElement>(
      "[data-start]"
    )
    if (!target) return
    const selecting = window.getSelection()?.isCollapsed === false
    if (selecting && target.tagName !== "BUTTON") return
    playFrom(media, Number(target.dataset.start))
  }

  const line = current >= 0 ? segments[current] : null
  return (
    <>
      {/* Clicks only refine what the time buttons already do by keyboard. */}
      <ol
        ref={list}
        onClick={jump}
        className="relative flex max-h-80 flex-col gap-1.5 overflow-y-auto overscroll-contain pr-1"
      >
        {segments.map((segment, index) => (
          <Line
            key={segment.start}
            segment={segment}
            first={timeline.firstOf[index]}
            current={current === index}
            active={current === index ? active : -1}
            playable={media !== null}
            range={range}
          />
        ))}
      </ol>
      {share ? (
        <ClipBar
          target={share}
          selected={selected}
          line={line ? { start: line.start, end: line.end } : null}
          onReset={clearSelected}
        />
      ) : null}
    </>
  )
}

const outside = (word: { start: number; end: number }, range?: Stretch) =>
  range !== undefined && (word.end <= range.start || word.start >= range.end)

/** A line re-renders only when the word being heard enters, moves in or leaves it. */
const Line = memo(function Line({
  segment,
  first,
  current,
  active,
  playable,
  range,
}: {
  segment: Segment
  first: number
  current: boolean
  active: number
  playable: boolean
  range?: Stretch
}) {
  const { t } = useTranslation()
  const time = clockTime(segment.start)
  const words = playable && segment.words.length > 0
  return (
    <li
      aria-current={current && !playable ? "true" : undefined}
      className={cn(
        "grid grid-cols-[2.75rem_1fr] gap-2 rounded-md text-sm/relaxed",
        // Without a player, the moment that was asked for is the line itself.
        current && !playable && "bg-foreground/[0.05]"
      )}
    >
      {playable ? (
        <button
          type="button"
          data-start={segment.start}
          aria-label={t("answers.transcript.playFrom", { time })}
          className={cn(
            "-mx-1 -my-0.5 h-fit justify-self-start rounded-sm px-1 py-1 font-mono text-xs text-faint-foreground tabular-nums transition-colors outline-none hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50",
            current && "text-foreground"
          )}
        >
          {time}
        </button>
      ) : (
        <span
          className={cn(
            "pt-0.5 font-mono text-xs text-faint-foreground tabular-nums",
            current && "text-foreground"
          )}
        >
          {time}
        </span>
      )}
      {words ? (
        <p className="text-pretty">
          {segment.words.map((word, index) => (
            <Fragment key={index}>
              {index > 0 ? " " : null}
              <span
                data-start={word.start}
                data-from={word.start}
                data-to={word.end}
                aria-current={first + index === active ? "true" : undefined}
                className={cn(
                  "cursor-pointer rounded-[0.2em] hover:bg-foreground/[0.06]",
                  outside(word, range) && "text-faint-foreground",
                  first + index === active && "marker"
                )}
              >
                {word.text}
              </span>
            </Fragment>
          ))}
        </p>
      ) : (
        <p
          data-from={segment.start}
          data-to={segment.end}
          className="text-pretty"
        >
          {segment.text}
        </p>
      )}
    </li>
  )
})

/**
 * Share a stretch with the job's team: what the reviewer selected, or else the
 * line being heard (the keyboard's way: jump to a line, then share it).
 */
function ClipBar({
  target,
  selected,
  line,
  onReset,
}: {
  target: ShareTarget
  selected: Stretch | null
  line: Stretch | null
  onReset: () => void
}) {
  const { t, i18n } = useTranslation()
  const [days, setDays] = useState<ClipDays>(7)
  const [copied, setCopied] = useState(false)
  const field = useRef<HTMLInputElement>(null)
  const stretch = selected ?? line
  const create = useMutation({
    mutationFn: (chosen: Stretch) =>
      createClip(target.applicationId, target.questionId, {
        start: chosen.start,
        // A word can be shorter than the shortest clip.
        end: Math.max(chosen.end, chosen.start + 1),
        days,
      }),
  })
  const made = create.data
  const fresh =
    made && stretch && made.start === stretch.start ? made : undefined
  const link = fresh ? `${window.location.origin}${fresh.path}` : ""
  const times = stretch
    ? { from: clockTime(stretch.start), to: clockTime(stretch.end) }
    : null

  async function copy(field: HTMLInputElement | null) {
    try {
      await navigator.clipboard.writeText(link)
    } catch {
      // No clipboard (an insecure origin, or denied): the link is selected to copy by hand.
      field?.focus()
      return
    }
    setCopied(true)
    window.setTimeout(() => setCopied(false), 2000)
  }

  return (
    <div
      role="group"
      aria-label={t("answers.clip.label")}
      className="flex flex-col gap-2 border-t pt-3"
    >
      {!stretch || !times ? (
        <p className="text-xs text-pretty text-faint-foreground">
          {t("answers.clip.hint")}
        </p>
      ) : fresh ? (
        <div className="flex flex-col gap-2">
          <div className="flex items-center gap-2">
            <Input
              ref={field}
              readOnly
              value={link}
              aria-label={t("answers.clip.link")}
              onFocus={(event) => event.currentTarget.select()}
              className="h-8 min-w-0 flex-1 font-mono text-xs"
            />
            <Button
              size="sm"
              variant="outline"
              onClick={() => void copy(field.current)}
            >
              {copied ? (
                <CheckIcon data-icon="inline-start" aria-hidden="true" />
              ) : (
                <CopyIcon data-icon="inline-start" aria-hidden="true" />
              )}
              {copied ? t("answers.clip.copied") : t("answers.clip.copy")}
            </Button>
          </div>
          <p
            role="status"
            className="text-xs text-pretty text-muted-foreground"
          >
            {t("answers.clip.ready", {
              date: shortDate(fresh.expires_at, i18n.language),
            })}{" "}
            <button
              type="button"
              onClick={() => {
                create.reset()
                onReset()
              }}
              className="font-medium text-foreground underline-offset-4 hover:underline focus-visible:rounded-sm focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
            >
              {t("answers.clip.another")}
            </button>
          </p>
        </div>
      ) : (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
          <span className="flex items-center gap-1.5 text-xs text-muted-foreground tabular-nums">
            <ScissorsIcon aria-hidden="true" className="size-3.5" />
            {selected
              ? t("answers.clip.selection", times)
              : t("answers.clip.line", times)}
          </span>
          <span className="ml-auto flex flex-wrap items-center gap-2">
            <span className="text-xs text-faint-foreground">
              {t("answers.clip.expiresIn")}
            </span>
            <ToggleGroup
              value={[String(days)]}
              onValueChange={(next) => {
                if (next[0]) setDays(Number(next[0]) as ClipDays)
              }}
              aria-label={t("answers.clip.expiresIn")}
              variant="outline"
              size="sm"
              spacing={0}
            >
              {CLIP_DAYS.map((option) => (
                <ToggleGroupItem
                  key={option}
                  value={String(option)}
                  className="h-8 px-2 text-xs text-muted-foreground data-pressed:bg-secondary data-pressed:text-foreground"
                >
                  {t("answers.clip.days", { count: option })}
                </ToggleGroupItem>
              ))}
            </ToggleGroup>
            <Button
              size="sm"
              disabled={create.isPending}
              onClick={() => create.mutate(stretch)}
            >
              <LinkIcon data-icon="inline-start" aria-hidden="true" />
              {create.isPending
                ? t("answers.clip.creating")
                : t("answers.clip.create")}
            </Button>
          </span>
        </div>
      )}
      {create.isError ? (
        <p role="alert" className="text-xs text-destructive">
          {errorMessage(t, create.error)}
        </p>
      ) : null}
    </div>
  )
}
