import { queryOptions } from "@tanstack/react-query"

import { api, type Schemas } from "@/api/client"
import { ApiError } from "@/api/errors"

export type PrivacySettings = Schemas["PrivacySettings"]
export type Retained = Schemas["Retained"]
export type Policy = Schemas["Policy"]
export type PublicNotice = Schemas["PublicNotice"]

type Result<T> = { data?: T; error?: unknown; response: Response }

async function unwrap<T>(call: Promise<Result<T>>): Promise<T> {
  const { data, error, response } = await call
  if (!response.ok) throw new ApiError(response.status, error)
  return data as T
}

export const privacyQuery = (companyId: string) =>
  queryOptions({
    queryKey: ["privacy", companyId],
    queryFn: () => unwrap(api.GET("/api/privacy/")),
  })

export function savePolicy(policy: Schemas["PolicyRequest"]) {
  return unwrap(api.PUT("/api/privacy/", { body: policy }))
}

export function publishNotice(body: Schemas["NoticeInputRequest"]) {
  return unwrap(api.POST("/api/privacy/notice/", { body }))
}

export function holdApplication(applicationId: number, reason: string) {
  return unwrap(
    api.POST("/api/applications/{id}/hold/", {
      params: { path: { id: applicationId } },
      body: { reason },
    })
  )
}

export function releaseHold(applicationId: number) {
  return unwrap(
    api.DELETE("/api/applications/{id}/hold/", {
      params: { path: { id: applicationId } },
    })
  )
}

export const publicNoticeQuery = (slug: string) =>
  queryOptions({
    queryKey: ["careers", slug, "privacy"],
    queryFn: () =>
      unwrap(
        api.GET("/api/careers/{slug}/privacy/", { params: { path: { slug } } })
      ),
  })
