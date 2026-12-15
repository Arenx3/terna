import { useTranslation } from "react-i18next"

import type { Job } from "@/api/jobs"
import { moneyRange } from "@/lib/format"

/** One line under a job's title: its area, where, how, and what it pays. */
export function JobFacts({ job }: { job: Job }) {
  const { t, i18n } = useTranslation()
  const pays =
    job.salary_min && job.salary_max && job.salary_currency
      ? t("careers.salary", {
          range: moneyRange(
            job.salary_min,
            job.salary_max,
            job.salary_currency,
            i18n.language
          ),
          period: job.salary_period
            ? t(`careers.periods.${job.salary_period}`)
            : "",
        }).trim()
      : ""
  const facts = [
    job.department,
    job.location,
    job.workplace ? t(`jobs.workplace.${job.workplace}`) : "",
    pays,
  ].filter(Boolean)
  if (!facts.length) return null
  return <p className="text-sm text-muted-foreground">{facts.join(" · ")}</p>
}
