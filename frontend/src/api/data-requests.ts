import { queryOptions } from "@tanstack/react-query"

import { api, type Schemas } from "@/api/client"
import { ApiError } from "@/api/errors"

export type DataRequestKind = Schemas["DataRequestKindEnum"]
export type DataRequestStatus = Schemas["DataRequestStatusEnum"]
export type PortalRequest = Schemas["PortalRequest"]
export type InboxRequest = Schemas["InboxRequest"]

export const REQUEST_KINDS: DataRequestKind[] = [
  "access",
  "rectification",
  "cancellation",
  "opposition",
]

type Result<T> = { data?: T; error?: unknown; response: Response }

async function unwrap<T>(call: Promise<Result<T>>): Promise<T> {
  const { data, error, response } = await call
  if (!response.ok) throw new ApiError(response.status, error)
  return data as T
}

// -- The person, from their portal and their email ---------------------------

export const portalRequestsQuery = (token: string) =>
  queryOptions({
    queryKey: ["portal", token, "requests"],
    queryFn: () =>
      unwrap(
        api.GET("/api/portal/{token}/requests/", {
          params: { path: { token } },
        })
      ),
  })

export function askForData(token: string, body: Schemas["NewRequestRequest"]) {
  return unwrap(
    api.POST("/api/portal/{token}/requests/", {
      params: { path: { token } },
      body,
    })
  )
}

export function confirmRequest(token: string) {
  return unwrap(
    api.POST("/api/data-requests/confirm/{token}/", {
      params: { path: { token } },
    })
  )
}

// -- The admins' inbox ---------------------------------------------------------

export const inboxQuery = (companyId: string) =>
  queryOptions({
    queryKey: ["data-requests", companyId],
    queryFn: () => unwrap(api.GET("/api/privacy/requests/")),
  })

export function startRequest(id: number) {
  return unwrap(
    api.POST("/api/privacy/requests/{id}/start/", {
      params: { path: { id } },
    })
  )
}

export function resolveRequest(id: number, body: Schemas["ResolveRequest"]) {
  return unwrap(
    api.POST("/api/privacy/requests/{id}/resolve/", {
      params: { path: { id } },
      body,
    })
  )
}

export function rejectRequest(id: number, reason: string) {
  return unwrap(
    api.POST("/api/privacy/requests/{id}/reject/", {
      params: { path: { id } },
      body: { reason },
    })
  )
}
