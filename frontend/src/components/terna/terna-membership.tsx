import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { ArrowRightIcon, PlusIcon } from "lucide-react"
import { useTranslation } from "react-i18next"
import { Link } from "react-router"

import { errorMessage } from "@/api/errors"
import type { Profile } from "@/api/profile"
import { asInput, saveFinalists, shortlistQuery } from "@/api/shortlists"
import { useRole } from "@/auth/roles"
import { useSession } from "@/auth/session"
import { Button } from "@/components/ui/button"

/** Whether this candidate is in the job's terna, and a way to put them there. */
export function TernaMembership({ profile }: { profile: Profile }) {
  const { t } = useTranslation()
  const { session } = useSession()
  const { canSeeJobs } = useRole()
  const queryClient = useQueryClient()
  const query = shortlistQuery(session?.company.id ?? "", profile.job.id)
  const terna = useQuery({ ...query, enabled: canSeeJobs })
  const add = useMutation({
    mutationFn: () =>
      saveFinalists(profile.job.id, [
        ...asInput(terna.data?.finalists ?? []),
        { application: profile.id, note: "", clips: [] },
      ]),
    onSuccess: (next) => queryClient.setQueryData(query.queryKey, next),
  })

  if (terna.isError) {
    return (
      <span className="text-faint-foreground">
        {t("terna.membership.notShared")}
      </span>
    )
  }
  if (!terna.data) return null
  const data = terna.data
  const at = data.finalists.findIndex((f) => f.application === profile.id)
  const link = (
    <Link
      to={`/jobs/${profile.job.id}/terna`}
      className="-my-0.5 inline-flex items-center gap-1 rounded-sm py-0.5 text-sm font-medium underline-offset-4 hover:underline focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
    >
      {t("terna.membership.view")}
      <ArrowRightIcon aria-hidden="true" className="size-3.5" />
    </Link>
  )
  const closed =
    profile.stage.kind === "hired" || profile.stage.kind === "rejected"

  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
      {at >= 0 ? (
        <span>
          {t("terna.membership.finalist", {
            position: at + 1,
            total: data.finalists.length,
          })}
        </span>
      ) : data.status === "decided" ? (
        <span className="text-faint-foreground">
          {t("terna.membership.decided")}
        </span>
      ) : data.finalists.length >= data.max_finalists ? (
        <span className="text-faint-foreground">
          {t("terna.membership.full", { count: data.max_finalists })}
        </span>
      ) : data.can_edit && !closed ? (
        <Button
          variant="ghost"
          size="xs"
          className="-ml-2"
          disabled={add.isPending}
          onClick={() => add.mutate()}
        >
          <PlusIcon data-icon="inline-start" aria-hidden="true" />
          {t("terna.membership.add")}
        </Button>
      ) : (
        <span className="text-faint-foreground">
          {t("terna.membership.notIn")}
        </span>
      )}
      {at >= 0 || data.finalists.length ? link : null}
      {add.isError ? (
        <span role="alert" className="text-xs text-destructive">
          {errorMessage(t, add.error)}
        </span>
      ) : null}
    </div>
  )
}
