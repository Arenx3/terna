import { queryOptions } from "@tanstack/react-query"

import { api, type Schemas } from "@/api/client"
import { ApiError } from "@/api/errors"

export type Schedule = Schemas["Schedule"]
export type WeeklyBlock = Schedule["weekly"][number]
export type TimeOff = Schemas["TimeOff"]
export type Interview = Schemas["Interview"]
export type InterviewMode = Interview["mode"]
export type NewInterview = Schemas["NewInterviewRequest"]

export const INTERVIEW_MODES: InterviewMode[] = ["video", "in_person", "phone"]
export const DURATIONS = [30, 45, 60, 90] as const

type Result<T> = { data?: T; error?: unknown; response: Response }

async function unwrap<T>(call: Promise<Result<T>>): Promise<T> {
  const { data, error, response } = await call
  if (!response.ok) throw new ApiError(response.status, error)
  return data as T
}

// Keyed by company: hours are per company, and switching must never show another's.
export const scheduleQuery = (companyId: string) =>
  queryOptions({
    queryKey: ["schedule", companyId],
    queryFn: () => unwrap(api.GET("/api/me/schedule/")),
  })

export function saveSchedule(schedule: Schedule) {
  return unwrap(api.PUT("/api/me/schedule/", { body: schedule }))
}

export const timeOffQuery = (companyId: string) =>
  queryOptions({
    queryKey: ["time-off", companyId],
    queryFn: () => unwrap(api.GET("/api/me/time-off/")),
  })

export function addTimeOff(body: {
  starts_at: string
  ends_at: string
  note?: string
}) {
  return unwrap(api.POST("/api/me/time-off/", { body }))
}

export function removeTimeOff(id: number) {
  return unwrap(
    api.DELETE("/api/me/time-off/{id}/", { params: { path: { id } } })
  )
}

export const applicationInterviewsQuery = (companyId: string, id: number) =>
  queryOptions({
    queryKey: ["applications", companyId, id, "interviews"],
    queryFn: () =>
      unwrap(
        api.GET("/api/applications/{id}/interviews/", {
          params: { path: { id } },
        })
      ),
  })

export function createInterview(id: number, body: NewInterview) {
  return unwrap(
    api.POST("/api/applications/{id}/interviews/", {
      params: { path: { id } },
      body,
    })
  )
}

export function cancelInterview(id: string) {
  return unwrap(
    api.POST("/api/interviews/{id}/cancel/", { params: { path: { id } } })
  )
}

export const interviewSlotsQuery = (companyId: string, id: string) =>
  queryOptions({
    queryKey: ["interviews", companyId, id, "slots"],
    queryFn: () =>
      unwrap(
        api.GET("/api/interviews/{id}/slots/", { params: { path: { id } } })
      ),
  })

// From the candidate's portal.

export const portalSlotsQuery = (token: string, id: string) =>
  queryOptions({
    queryKey: ["portal", token, "interviews", id, "slots"],
    queryFn: () =>
      unwrap(
        api.GET("/api/portal/{token}/interviews/{id}/slots/", {
          params: { path: { token, id } },
        })
      ),
    retry: false,
  })

export function bookInterview(token: string, id: string, startsAt: string) {
  return unwrap(
    api.POST("/api/portal/{token}/interviews/{id}/book/", {
      params: { path: { token, id } },
      body: {
        starts_at: startsAt,
        timezone: Intl.DateTimeFormat().resolvedOptions().timeZone,
      },
    })
  )
}

export function calendarUrl(token: string, id: string) {
  return `/api/portal/${token}/interviews/${id}/calendar/`
}

/** Times grouped by the day they fall on where the viewer is. */
export function byDay(starts: string[], language: string) {
  const day = new Intl.DateTimeFormat(language, {
    weekday: "long",
    day: "numeric",
    month: "long",
  })
  const groups = new Map<string, string[]>()
  for (const start of starts) {
    const key = day.format(new Date(start))
    groups.set(key, [...(groups.get(key) ?? []), start])
  }
  return [...groups.entries()]
}

export function clock(iso: string, language: string) {
  return new Intl.DateTimeFormat(language, {
    hour: "numeric",
    minute: "2-digit",
  }).format(new Date(iso))
}

export function fullWhen(iso: string, language: string) {
  return new Intl.DateTimeFormat(language, {
    weekday: "long",
    day: "numeric",
    month: "long",
    hour: "numeric",
    minute: "2-digit",
    timeZoneName: "short",
  }).format(new Date(iso))
}
