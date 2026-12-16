import { useMutation, useQueryClient } from "@tanstack/react-query"
import { LockIcon } from "lucide-react"
import { useTranslation } from "react-i18next"

import { errorMessage } from "@/api/errors"
import { releaseHold } from "@/api/privacy"
import type { Profile } from "@/api/profile"
import { useSession } from "@/auth/session"
import { Button } from "@/components/ui/button"
import { relativeTime } from "@/lib/format"

/** Why this application is kept past the retention policy, and by whom; nothing when it isn't. */
export function HoldRow({ profile }: { profile: Profile }) {
  const { t, i18n } = useTranslation()
  const { session } = useSession()
  const queryClient = useQueryClient()
  const refresh = () =>
    queryClient.invalidateQueries({
      queryKey: ["applications", session?.company.id ?? "", profile.id],
    })
  const release = useMutation({
    mutationFn: () => releaseHold(profile.id),
    onSuccess: () => void refresh(),
  })

  if (profile.hold_reason) {
    return (
      <div className="flex flex-col gap-0.5">
        <span className="flex items-center gap-1.5">
          <LockIcon aria-hidden="true" className="size-3.5 shrink-0" />
          <q className="text-pretty">{profile.hold_reason}</q>
        </span>
        <span className="flex flex-wrap items-center gap-x-2 text-xs text-faint-foreground">
          {t("privacy.held.by", {
            name: profile.held_by_name,
            time: profile.held_at
              ? relativeTime(profile.held_at, i18n.language)
              : "",
          })}
          {profile.can_manage ? (
            <Button
              variant="ghost"
              size="xs"
              disabled={release.isPending}
              onClick={() => release.mutate()}
            >
              {t("privacy.held.release")}
            </Button>
          ) : null}
        </span>
        {release.isError ? (
          <span role="alert" className="text-xs text-destructive">
            {errorMessage(t, release.error)}
          </span>
        ) : null}
      </div>
    )
  }
  return null
}
