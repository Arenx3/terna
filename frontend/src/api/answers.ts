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
