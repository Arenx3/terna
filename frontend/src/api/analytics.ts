import { keepPreviousData, queryOptions } from "@tanstack/react-query"

import { api, type Schemas } from "@/api/client"
import { ApiError } from "@/api/errors"

export type Analytics = Schemas["Analytics"]
export type FunnelStep = Schemas["FunnelStep"]
export type StageTime = Schemas["StageTime"]
export type SourceResult = Schemas["SourceResult"]
export type FormatResult = Schemas["FormatResult"]
export type Waiting = Schemas["Waiting"]

export const PERIODS = [30, 90, 180, 365] as const
export type Period = (typeof PERIODS)[number]
export const DEFAULT_PERIOD: Period = 90

export function isPeriod(value: number): value is Period {
  return PERIODS.some((period) => period === value)
}

type Result<T> = { data?: T; error?: unknown; response: Response }

async function unwrap<T>(call: Promise<Result<T>>): Promise<T> {
  const { data, error, response } = await call
  if (!response.ok) throw new ApiError(response.status, error)
  return data as T
}

// Keyed by company: switching companies never shows the previous one's figures.
export const analyticsQuery = (companyId: string, days: Period, job?: string) =>
  queryOptions({
    queryKey: ["analytics", companyId, days, job ?? "all"],
    queryFn: () =>
      unwrap(
        api.GET("/api/analytics/", {
          params: { query: { days, job } },
        })
      ),
    // A new period or job keeps the last figures on screen until the new ones land.
    placeholderData: keepPreviousData,
  })

export function saveAlertDays(days: number) {
  return unwrap(api.PUT("/api/analytics/alerts/", { body: { days } }))
}
