import { useQuery } from "@tanstack/react-query"
import { useTranslation } from "react-i18next"

import { jobApplicationsQuery } from "@/api/applications"
import { shortlistQuery } from "@/api/shortlists"
import { useSession } from "@/auth/session"
import { PageTab, PageTabs } from "@/components/page-tabs"

/** A job's faces: who applied, what they said, its finalists, and how it's set up. */
export function JobTabs({ jobId }: { jobId: string }) {
  const { t } = useTranslation()
  const { session } = useSession()
  const applications = useQuery(
    jobApplicationsQuery(session?.company.id ?? "", jobId)
  )
  const terna = useQuery(shortlistQuery(session?.company.id ?? "", jobId))

  return (
    <PageTabs label={t("candidates.tabsLabel")}>
      <PageTab to={`/jobs/${jobId}/candidates`}>
        {t("candidates.tab")}
        {applications.data ? (
          <span className="font-mono text-xs text-faint-foreground tabular-nums">
            {applications.data.length}
          </span>
        ) : null}
      </PageTab>
      <PageTab to={`/jobs/${jobId}/answers`}>
        {t("candidates.answersTab")}
      </PageTab>
      <PageTab to={`/jobs/${jobId}/terna`}>
        {t("terna.tab")}
        {terna.data?.finalists.length ? (
          <span className="font-mono text-xs text-faint-foreground tabular-nums">
            {terna.data.finalists.length}
          </span>
        ) : null}
      </PageTab>
      <PageTab to={`/jobs/${jobId}`} end>
        {t("candidates.settingsTab")}
      </PageTab>
    </PageTabs>
  )
}
