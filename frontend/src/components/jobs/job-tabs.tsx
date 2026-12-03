import { useQuery } from "@tanstack/react-query"
import { useTranslation } from "react-i18next"
import { NavLink } from "react-router"

import { jobApplicationsQuery } from "@/api/applications"
import { shortlistQuery } from "@/api/shortlists"
import { useSession } from "@/auth/session"
import { cn } from "@/lib/utils"

/** A job's faces: who applied, what they said, its finalists, and how it's set up. */
export function JobTabs({ jobId }: { jobId: string }) {
  const { t } = useTranslation()
  const { session } = useSession()
  const applications = useQuery(
    jobApplicationsQuery(session?.company.id ?? "", jobId)
  )
  const terna = useQuery(shortlistQuery(session?.company.id ?? "", jobId))
  const tab = ({ isActive }: { isActive: boolean }) =>
    cn(
      "-mb-px inline-flex items-center gap-2 border-b-2 px-1 pb-2.5 text-sm font-medium transition-colors focus-visible:rounded-sm focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none",
      isActive
        ? "border-foreground text-foreground"
        : "border-transparent text-muted-foreground hover:text-foreground"
    )

  return (
    <nav
      aria-label={t("candidates.tabsLabel")}
      className="flex [scrollbar-width:none] gap-6 overflow-x-auto overflow-y-hidden border-b *:shrink-0"
    >
      <NavLink to={`/jobs/${jobId}/candidates`} className={tab}>
        {t("candidates.tab")}
        {applications.data ? (
          <span className="font-mono text-xs text-faint-foreground tabular-nums">
            {applications.data.length}
          </span>
        ) : null}
      </NavLink>
      <NavLink to={`/jobs/${jobId}/answers`} className={tab}>
        {t("candidates.answersTab")}
      </NavLink>
      <NavLink to={`/jobs/${jobId}/terna`} className={tab}>
        {t("terna.tab")}
        {terna.data?.finalists.length ? (
          <span className="font-mono text-xs text-faint-foreground tabular-nums">
            {terna.data.finalists.length}
          </span>
        ) : null}
      </NavLink>
      <NavLink to={`/jobs/${jobId}`} end className={tab}>
        {t("candidates.settingsTab")}
      </NavLink>
    </nav>
  )
}
