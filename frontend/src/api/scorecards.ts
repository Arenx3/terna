import { queryOptions } from "@tanstack/react-query"

import { api, type Schemas } from "@/api/client"
import { ApiError } from "@/api/errors"

export type Competency = Schemas["Competency"]
export type Scorecard = Schemas["Scorecard"]
export type Rating = Scorecard["ratings"][number]
export type Recommendation = Exclude<Scorecard["recommendation"], "">
export type PanelScorecards = Schemas["PanelScorecards"]
export type ScorecardInput = Schemas["ScorecardInputRequest"]

export const SCORES = [1, 2, 3, 4] as const
export const RECOMMENDATIONS: Recommendation[] = [
  "strong_yes",
  "yes",
  "no",
  "strong_no",
]

type Result<T> = { data?: T; error?: unknown; response: Response }

async function unwrap<T>(call: Promise<Result<T>>): Promise<T> {
  const { data, error, response } = await call
  if (!response.ok) throw new ApiError(response.status, error)
  return data as T
}

export const competenciesQuery = (companyId: string, jobId: string) =>
  queryOptions({
    queryKey: ["jobs", companyId, jobId, "competencies"],
    queryFn: () =>
      unwrap(
        api.GET("/api/jobs/{id}/competencies/", {
          params: { path: { id: jobId } },
        })
      ),
  })

export function saveCompetencies(
  jobId: string,
  items: { name: string; guidance: string }[]
) {
  return unwrap(
    api.PUT("/api/jobs/{id}/competencies/", {
      params: { path: { id: jobId } },
      body: items,
    })
  )
}

export const panelScorecardsQuery = (
  companyId: string,
  applicationId: number
) =>
  queryOptions({
    queryKey: ["applications", companyId, applicationId, "scorecards"],
    queryFn: () =>
      unwrap(
        api.GET("/api/applications/{id}/scorecards/", {
          params: { path: { id: applicationId } },
        })
      ),
  })

export const myScorecardQuery = (companyId: string, interviewId: string) =>
  queryOptions({
    queryKey: ["interviews", companyId, interviewId, "scorecard"],
    queryFn: () =>
      unwrap(
        api.GET("/api/interviews/{id}/scorecard/", {
          params: { path: { id: interviewId } },
        })
      ),
  })

export function saveDraft(interviewId: string, body: ScorecardInput) {
  return unwrap(
    api.PUT("/api/interviews/{id}/scorecard/", {
      params: { path: { id: interviewId } },
      body,
    })
  )
}

export function submitScorecard(interviewId: string, body: ScorecardInput) {
  return unwrap(
    api.POST("/api/interviews/{id}/scorecard/submit/", {
      params: { path: { id: interviewId } },
      body,
    })
  )
}

export function correctScorecard(
  interviewId: string,
  body: ScorecardInput & { reason: string }
) {
  return unwrap(
    api.POST("/api/interviews/{id}/scorecard/correct/", {
      params: { path: { id: interviewId } },
      body,
    })
  )
}
