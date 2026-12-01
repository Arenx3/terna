import { queryOptions } from "@tanstack/react-query"

import { api, type Schemas } from "@/api/client"
import { ApiError } from "@/api/errors"

export type Portal = Schemas["Portal"]
export type PortalApplication = Schemas["PortalApplication"]
export type PortalStep = PortalApplication["step"]

export const PORTAL_STEPS: PortalStep[] = [
  "received",
  "in_review",
  "interview",
  "finished",
]

// The team moves cards all day: the portal looks again this often while open.
const REFRESH_MS = 15_000

type Result<T> = { data?: T; error?: unknown; response: Response }

async function unwrap<T>(call: Promise<Result<T>>): Promise<T> {
  const { data, error, response } = await call
  if (!response.ok) throw new ApiError(response.status, error)
  return data as T
}

const tokenPath = (token: string) => ({ params: { path: { token } } })

export const portalQuery = (token: string) =>
  queryOptions({
    queryKey: ["portal", token],
    queryFn: () => unwrap(api.GET("/api/portal/{token}/", tokenPath(token))),
    retry: false,
    refetchInterval: (query) => (query.state.error ? false : REFRESH_MS),
  })

export function withdraw(token: string, id: number) {
  return unwrap(
    api.POST("/api/portal/{token}/applications/{id}/withdraw/", {
      params: { path: { token, id } },
    })
  )
}

export function renewLink(token: string) {
  return unwrap(api.POST("/api/portal/{token}/renew/", tokenPath(token)))
}

export function requestLink(slug: string, email: string) {
  return unwrap(
    api.POST("/api/careers/{slug}/portal-link/", {
      params: { path: { slug } },
      body: { email },
    })
  )
}
