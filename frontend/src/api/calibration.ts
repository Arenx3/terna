import { queryOptions } from "@tanstack/react-query"

import { api, type Schemas } from "@/api/client"
import { ApiError } from "@/api/errors"

export type Calibration = Schemas["Calibration"]
export type InterviewerCalibration = Calibration["interviewers"][number]
export type Deviation = Schemas["Deviation"]
export type Evidence = Schemas["CalibrationEvidence"]

type Result<T> = { data?: T; error?: unknown; response: Response }

async function unwrap<T>(call: Promise<Result<T>>): Promise<T> {
  const { data, error, response } = await call
  if (!response.ok) throw new ApiError(response.status, error)
  return data as T
}

export const calibrationQuery = (companyId: string, job?: string) =>
  queryOptions({
    queryKey: ["calibration", companyId, job ?? "all"],
    queryFn: () =>
      unwrap(api.GET("/api/calibration/", { params: { query: { job } } })),
  })

export const evidenceQuery = (
  companyId: string,
  userId: string,
  job?: string
) =>
  queryOptions({
    queryKey: ["calibration", companyId, job ?? "all", userId],
    queryFn: () =>
      unwrap(
        api.GET("/api/calibration/{user_id}/", {
          params: { path: { user_id: userId }, query: { job } },
        })
      ),
  })
