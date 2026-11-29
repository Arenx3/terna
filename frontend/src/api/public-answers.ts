import { queryOptions } from "@tanstack/react-query"

import { api, type Schemas } from "@/api/client"
import { ApiError } from "@/api/errors"

export type AnswersPage = Schemas["PublicAnswers"]
export type PageQuestion = AnswersPage["questions"][number]

type Result<T> = { data?: T; error?: unknown; response: Response }

async function unwrap<T>(call: Promise<Result<T>>): Promise<T> {
  const { data, error, response } = await call
  if (!response.ok) throw new ApiError(response.status, error)
  return data as T
}

const tokenPath = (token: string) => ({ params: { path: { token } } })
const questionPath = (token: string, id: number) => ({
  params: { path: { token, question_id: id } },
})

/** The candidate's questions and answers, through their private link. */
export const answersPageQuery = (token: string) =>
  queryOptions({
    queryKey: ["answers-page", token],
    queryFn: () => unwrap(api.GET("/api/answers/{token}/", tokenPath(token))),
    retry: false,
  })

export function startAnswering(token: string) {
  return unwrap(api.POST("/api/answers/{token}/start/", tokenPath(token)))
}

export function saveText(token: string, id: number, text: string) {
  return unwrap(
    api.PUT("/api/answers/{token}/questions/{question_id}/", {
      ...questionPath(token, id),
      body: { format: "text", text },
    })
  )
}

/** A take starts: it counts now, before it's saved, so a reload doesn't give it back. */
export function startTake(
  token: string,
  id: number,
  format: "audio" | "video"
) {
  return unwrap(
    api.POST("/api/answers/{token}/questions/{question_id}/takes/", {
      ...questionPath(token, id),
      body: { format },
    })
  )
}

export function submitAnswers(token: string) {
  return unwrap(api.POST("/api/answers/{token}/submit/", tokenPath(token)))
}

export type UploadStatus = "uploading" | "offline" | "retrying" | "checking"
export type UploadProgress = { fraction: number; status: UploadStatus }
type Report = (progress: UploadProgress) => void

/** A take to upload: `id` ties an upload in progress to this take and no other. */
export type Take = {
  id: string
  blob: Blob
  format: "audio" | "video"
  seconds: number
}

/** An upload in progress, remembered across reloads: it resumes, it doesn't restart. */
type UploadState = {
  take: string
  ticket: string
  size: number
  partSize: number
  partCount: number
}

const UPLOAD_PREFIX = "terna.upload:"
const uploadKey = (token: string, id: number) =>
  `${UPLOAD_PREFIX}${token}:${id}`
// Parts in flight at once, and how long one may go without moving a byte.
const PARALLEL_PARTS = 3
const STALL_MS = 30_000
// Failures in a row, with the connection up, before saying so.
const MAX_FAILURES = 6

function readUpload(token: string, id: number, take: Take): UploadState | null {
  try {
    const state = JSON.parse(
      localStorage.getItem(uploadKey(token, id)) ?? "null"
    ) as UploadState | null
    return state?.take === take.id && state.size === take.blob.size
      ? state
      : null
  } catch {
    return null
  }
}

function writeUpload(token: string, id: number, state: UploadState) {
  try {
    localStorage.setItem(uploadKey(token, id), JSON.stringify(state))
  } catch {
    // Full or blocked: the upload still runs, it just won't resume after a reload.
  }
}

/** Whether this take was being uploaded when the page went away. */
export function hasUpload(token: string, id: number, take: Take): boolean {
  return readUpload(token, id, take) !== null
}

export function forgetUpload(token: string, id: number) {
  localStorage.removeItem(uploadKey(token, id))
}

export function forgetUploads(token: string) {
  Object.keys(localStorage)
    .filter((key) => key.startsWith(`${UPLOAD_PREFIX}${token}:`))
    .forEach((key) => localStorage.removeItem(key))
}

/** Worth another try: the connection, storage or the server, not the recording. */
function retryable(error: unknown): boolean {
  if (!(error instanceof ApiError)) return true // fetch itself failed: offline
  if (error.code === "upload_incomplete") return true
  // 0: the request never completed. 403: a part's signed URL ran out; ask again.
  return (
    error.status === 0 ||
    error.status === 403 ||
    error.status === 429 ||
    error.status >= 500
  )
}

function whenOnline(): Promise<void> {
  if (navigator.onLine) return Promise.resolve()
  return new Promise((resolve) =>
    window.addEventListener("online", () => resolve(), { once: true })
  )
}

const wait = (ms: number) =>
  new Promise<void>((resolve) => window.setTimeout(resolve, ms))

/** One part, straight to storage, with its progress; it gives up when stalled. */
function sendPart(
  url: string,
  body: Blob,
  onProgress: (loaded: number) => void,
  signal: AbortSignal
): Promise<void> {
  return new Promise((resolve, reject) => {
    const request = new XMLHttpRequest()
    let stall = 0
    const watch = () => {
      window.clearTimeout(stall)
      stall = window.setTimeout(() => request.abort(), STALL_MS)
    }
    const fail = () => {
      window.clearTimeout(stall)
      reject(new ApiError(0, null))
    }
    request.open("PUT", url)
    request.upload.onprogress = (event) => {
      watch()
      onProgress(event.loaded)
    }
    request.onload = () => {
      window.clearTimeout(stall)
      if (request.status < 300) resolve()
      else reject(new ApiError(request.status, null))
    }
    request.onerror = fail
    request.onabort = fail
    // The round already failed: this part waits for the next one.
    if (signal.aborted) {
      reject(new ApiError(0, null))
      return
    }
    signal.addEventListener("abort", () => request.abort(), { once: true })
    watch()
    request.send(body)
  })
}

async function upload(
  token: string,
  id: number,
  take: Take,
  report: Report
): Promise<AnswersPage> {
  const { blob } = take
  let state = readUpload(token, id, take)
  let restarted = false
  let failures = 0
  let confirmed = -1
  // Bytes of whole parts in storage: what a pause keeps, unlike a part halfway.
  let safe = 0
  const say = (fraction: number, status: UploadStatus) =>
    report({ fraction, status })
  const partBytes = (n: number, s: UploadState) =>
    n < s.partCount ? s.partSize : s.size - s.partSize * (s.partCount - 1)

  for (;;) {
    try {
      if (!state) {
        const opened = await unwrap(
          api.POST("/api/answers/{token}/questions/{question_id}/upload/", {
            ...questionPath(token, id),
            body: {
              format: take.format,
              content_type: blob.type,
              size: blob.size,
            },
          })
        )
        state = {
          take: take.id,
          ticket: opened.ticket,
          size: blob.size,
          partSize: opened.part_size,
          partCount: opened.part_count,
        }
        writeUpload(token, id, state)
      }
      const current = state
      // Each round asks storage what arrived, then sends what's missing.
      for (;;) {
        const progress = await unwrap(
          api.POST(
            "/api/answers/{token}/questions/{question_id}/upload/parts/",
            { ...questionPath(token, id), body: { ticket: current.ticket } }
          )
        )
        if (progress.uploaded.length > confirmed) failures = 0
        confirmed = progress.uploaded.length
        const done = progress.uploaded.reduce(
          (sum, n) => sum + partBytes(n, current),
          0
        )
        safe = done / current.size
        say(safe, "uploading")
        if (progress.urls.length === 0) break

        const moving = new Map<number, number>()
        const round = new AbortController()
        // A dropped connection fails every part at once, now, not after a stall.
        const offline = () => round.abort()
        window.addEventListener("offline", offline)
        const queue = [...progress.urls]
        const worker = async () => {
          for (let next = queue.shift(); next; next = queue.shift()) {
            const start = (next.part_number - 1) * current.partSize
            const part = next.part_number
            await sendPart(
              next.url,
              blob.slice(start, start + partBytes(part, current)),
              (loaded) => {
                moving.set(part, loaded)
                const sent = [...moving.values()].reduce((a, b) => a + b, 0)
                say(Math.min(1, (done + sent) / current.size), "uploading")
              },
              round.signal
            )
            const whole = partBytes(part, current)
            moving.set(part, whole)
            safe += whole / current.size
          }
        }
        try {
          await Promise.all(
            Array.from({ length: PARALLEL_PARTS }, () => worker())
          )
        } catch (error) {
          round.abort()
          throw error
        } finally {
          window.removeEventListener("offline", offline)
        }
      }

      say(1, "checking")
      const page = await unwrap(
        api.PUT("/api/answers/{token}/questions/{question_id}/", {
          ...questionPath(token, id),
          body: {
            format: take.format,
            upload: current.ticket,
            duration_seconds: Math.max(1, Math.round(take.seconds)),
          },
        })
      )
      forgetUpload(token, id)
      return page
    } catch (error) {
      if (
        error instanceof ApiError &&
        error.code === "recording_upload_expired" &&
        !restarted
      ) {
        // Too old to resume: the recording is still here, send it again.
        restarted = true
        state = null
        confirmed = -1
        safe = 0
        forgetUpload(token, id)
        continue
      }
      if (!retryable(error)) {
        if (error instanceof ApiError && error.code === "invalid_recording")
          forgetUpload(token, id)
        throw error
      }
      if (!navigator.onLine) {
        say(safe, "offline")
        await whenOnline()
        continue
      }
      failures += 1
      if (failures > MAX_FAILURES) throw error
      say(safe, "retrying")
      await wait(Math.min(15_000, 1000 * 2 ** (failures - 1)))
    }
  }
}

// One upload per take, even when its question is opened again while it runs.
type Job = {
  done: Promise<AnswersPage>
  listeners: Set<Report>
  last?: UploadProgress
}
const running = new Map<string, Job>()

/**
 * Save a recording: upload it straight to storage in parts, then keep it as the
 * answer. A dropped connection waits and goes on; a reload resumes it (see
 * `hasUpload`) from the last part storage confirmed, never from zero.
 */
export function saveRecording(
  token: string,
  id: number,
  take: Take,
  report: Report
): Promise<AnswersPage> {
  const key = `${token}:${id}:${take.id}`
  let job = running.get(key)
  if (!job) {
    const listeners = new Set<Report>()
    const created: Job = {
      listeners,
      done: upload(token, id, take, (progress) => {
        created.last = progress
        listeners.forEach((listener) => listener(progress))
      }).finally(() => running.delete(key)),
    }
    job = created
    running.set(key, job)
  }
  const current = job
  current.listeners.add(report)
  if (current.last) report(current.last)
  return current.done.finally(() => current.listeners.delete(report))
}
