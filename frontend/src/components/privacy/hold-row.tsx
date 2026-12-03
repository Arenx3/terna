import { useMutation, useQueryClient } from "@tanstack/react-query"
import { LockIcon } from "lucide-react"
import { useState } from "react"
import { useTranslation } from "react-i18next"

import { errorMessage } from "@/api/errors"
import { releaseHold } from "@/api/privacy"
import type { Profile } from "@/api/profile"
import { useSession } from "@/auth/session"
import { HoldDialog } from "@/components/privacy/hold-dialog"
import { Button } from "@/components/ui/button"
import { useCandidateName } from "@/lib/candidate"
import { relativeTime } from "@/lib/format"

/** Whether this application is kept past the retention policy, and why. */
export function HoldRow({ profile }: { profile: Profile }) {
  const { t, i18n } = useTranslation()
  const { session } = useSession()
  const queryClient = useQueryClient()
  const name = useCandidateName()(profile)
  const [holding, setHolding] = useState(false)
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
  if (!profile.can_manage) {
    return (
      <span className="text-faint-foreground">{t("privacy.hold.policy")}</span>
    )
  }
  return (
    <div className="flex flex-wrap items-center gap-2">
      <span className="text-faint-foreground">{t("privacy.hold.policy")}</span>
      <Button variant="ghost" size="xs" onClick={() => setHolding(true)}>
        <LockIcon data-icon="inline-start" aria-hidden="true" />
        {t("privacy.hold.short")}
      </Button>
      <HoldDialog
        applicationId={profile.id}
        name={name}
        open={holding}
        onOpenChange={setHolding}
        onDone={() => void refresh()}
      />
    </div>
  )
}
