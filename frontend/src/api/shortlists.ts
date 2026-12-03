import { queryOptions } from "@tanstack/react-query"

import { api, type Schemas } from "@/api/client"
import { ApiError } from "@/api/errors"

export type Shortlist = Schemas["Shortlist"]
export type Finalist = Schemas["Finalist"]
export type ClipSummary = Schemas["ClipSummary"]
export type CompetencySummary = Schemas["CompetencySummary"]
export type Closing = Schemas["Closing"]
export type ClosingDraft = Schemas["ClosingDraft"]
export type FinalistInput = Schemas["FinalistInputRequest"]
export type ShareDays = Schemas["DaysEnum"]

export const SHARE_DAYS: ShareDays[] = [1, 7, 30]
export const MAX_CLIPS = 3

type Result<T> = { data?: T; error?: unknown; response: Response }

async function unwrap<T>(call: Promise<Result<T>>): Promise<T> {
  const { data, error, response } = await call
  if (!response.ok) throw new ApiError(response.status, error)
  return data as T
}

export const shortlistQuery = (companyId: string, jobId: string) =>
  queryOptions({
    queryKey: ["jobs", companyId, jobId, "shortlist"],
    queryFn: () =>
      unwrap(
        api.GET("/api/jobs/{id}/shortlist/", {
          params: { path: { id: jobId } },
        })
      ),
    // A 404 is an answer (not shared with you yet), not a hiccup to retry.
    retry: (count, error) =>
      !(error instanceof ApiError && error.status < 500) && count < 2,
  })

export const sharedShortlistQuery = (companyId: string, token: string) =>
  queryOptions({
    queryKey: ["shortlists", companyId, token],
    queryFn: () =>
      unwrap(
        api.GET("/api/shortlists/{token}/", { params: { path: { token } } })
      ),
    retry: (count, error) =>
      !(error instanceof ApiError && error.status < 500) && count < 2,
  })

export const closingQuery = (companyId: string, jobId: string) =>
  queryOptions({
    queryKey: ["jobs", companyId, jobId, "shortlist", "closing"],
    queryFn: () =>
      unwrap(
        api.GET("/api/jobs/{id}/shortlist/closing/", {
          params: { path: { id: jobId } },
        })
      ),
  })

/** What a terna's finalists are, as the API takes them back. */
export function asInput(finalists: Finalist[]): FinalistInput[] {
  return finalists.map((finalist) => ({
    application: finalist.application,
    note: finalist.note,
    clips: finalist.clips.map((clip) => clip.id),
  }))
}

export function saveFinalists(jobId: string, finalists: FinalistInput[]) {
  return unwrap(
    api.PUT("/api/jobs/{id}/shortlist/", {
      params: { path: { id: jobId } },
      body: finalists,
    })
  )
}

export function shareShortlist(jobId: string, days: ShareDays) {
  return unwrap(
    api.POST("/api/jobs/{id}/shortlist/share/", {
      params: { path: { id: jobId } },
      body: { days },
    })
  )
}

export function decideShortlist(
  jobId: string,
  body: Schemas["DecideInputRequest"]
) {
  return unwrap(
    api.POST("/api/jobs/{id}/shortlist/decide/", {
      params: { path: { id: jobId } },
      body,
    })
  )
}
