import { queryOptions } from "@tanstack/react-query"

import { api, type Schemas } from "@/api/client"
import { ApiError } from "@/api/errors"

export type AnswersState = Schemas["AnswersState"]
export type AnswerFormat = Schemas["AnswerFormatEnum"]
export type AnswersStatus = Schemas["AnswersStatusEnum"]
export type Question = Schemas["Question"]

export const ANSWER_FORMATS: AnswerFormat[] = ["text", "audio", "video"]

type Result<T> = { data?: T; error?: unknown; response: Response }

async function unwrap<T>(call: Promise<Result<T>>): Promise<T> {
  const { data, error, response } = await call
  if (!response.ok) throw new ApiError(response.status, error)
  return data as T
}

const path = (id: number) => ({ params: { path: { id } } })

/** A candidate's answers to the job's questions, and where the invitation stands. */
export const answersQuery = (companyId: string, id: number) =>
  queryOptions({
    queryKey: ["applications", companyId, id, "answers"],
    queryFn: () => unwrap(api.GET("/api/applications/{id}/answers/", path(id))),
  })

/** Email the candidate their private link (again, if they lost it). */
export function inviteToAnswer(id: number) {
  return unwrap(api.POST("/api/applications/{id}/answers/invite/", path(id)))
}

export type AnswersSearch = Schemas["AnswersSearch"]
export type SearchResult = Schemas["SearchResult"]
export type Clip = Schemas["Clip"]
export type ClipCreated = Schemas["ClipCreated"]
export type ClipDays = Schemas["DaysEnum"]

export const CLIP_DAYS: ClipDays[] = [1, 7, 30]

/**
 * What a job's candidates said about something: by their words at once, and by
 * meaning once the ml worker has read the query (`meaning: "pending"` until then).
 */
export const answersSearchQuery = (
  companyId: string,
  jobId: string,
  query: string
) =>
  queryOptions({
    queryKey: ["jobs", companyId, jobId, "answers-search", query],
    queryFn: () =>
      unwrap(
        api.GET("/api/jobs/{id}/answers/search/", {
          params: { path: { id: jobId }, query: { q: query } },
        })
      ),
    enabled: query.length >= 2,
  })

/** Share a stretch of an answer with the job's team, until the link expires. */
export function createClip(
  applicationId: number,
  questionId: number,
  body: { start: number; end: number; days: ClipDays }
) {
  return unwrap(
    api.POST("/api/applications/{id}/answers/{question_id}/clips/", {
      params: { path: { id: applicationId, question_id: questionId } },
      body,
    })
  )
}

/** A shared clip, as the team opens it. Expired or not theirs: an error, no retry. */
export const clipQuery = (companyId: string, token: string) =>
  queryOptions({
    queryKey: ["clips", companyId, token],
    queryFn: () =>
      unwrap(api.GET("/api/clips/{token}/", { params: { path: { token } } })),
    retry: false,
  })
