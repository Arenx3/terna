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

/**
 * Save a recording: ask where to upload it, upload it straight to storage (with
 * progress), then keep it as the answer.
 */
export async function saveRecording(
  token: string,
  id: number,
  recording: { blob: Blob; format: "audio" | "video"; seconds: number },
  onProgress: (fraction: number) => void
) {
  const upload = await unwrap(
    api.POST("/api/answers/{token}/questions/{question_id}/upload/", {
      ...questionPath(token, id),
      body: {
        format: recording.format,
        content_type: recording.blob.type,
        size: recording.blob.size,
      },
    })
  )
  await new Promise<void>((resolve, reject) => {
    const request = new XMLHttpRequest()
    request.open("PUT", upload.upload_url)
    request.setRequestHeader("Content-Type", upload.content_type)
    request.upload.onprogress = (event) => {
      if (event.lengthComputable) onProgress(event.loaded / event.total)
    }
    request.onload = () =>
      request.status < 300
        ? resolve()
        : reject(new ApiError(request.status, null))
    request.onerror = () => reject(new ApiError(0, null))
    request.send(recording.blob)
  })
  return unwrap(
    api.PUT("/api/answers/{token}/questions/{question_id}/", {
      ...questionPath(token, id),
      body: {
        format: recording.format,
        upload: upload.ticket,
        duration_seconds: Math.max(1, Math.round(recording.seconds)),
      },
    })
  )
}
