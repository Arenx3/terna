import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { BellRingIcon } from "lucide-react"
import { useId, useState, type FormEvent } from "react"
import { useTranslation } from "react-i18next"
import { Link, useSearchParams } from "react-router"

import {
  analyticsQuery,
  DEFAULT_PERIOD,
  isPeriod,
  PERIODS,
  saveAlertDays,
  type Analytics,
  type Period,
  type Waiting,
} from "@/api/analytics"
import { errorMessage } from "@/api/errors"
import { jobsQuery } from "@/api/jobs"
import { useRole } from "@/auth/roles"
import { useSession } from "@/auth/session"
import {
  ChartCard,
  FormatsChart,
  FormatsTable,
  FunnelChart,
  FunnelTable,
  SourcesChart,
  SourcesLegend,
  SourcesTable,
  StageTimesChart,
  StageTimesTable,
  useNumbers,
} from "@/components/analytics/charts"
import { ChoiceSelect } from "@/components/choice-select"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Skeleton } from "@/components/ui/skeleton"
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group"
import { useDocumentTitle } from "@/hooks/use-document-title"
import { relativeTime } from "@/lib/format"
import { cn } from "@/lib/utils"

/**
 * Where the process gets stuck and which sources bring the people who get hired.
 * The period and the job live in the address, so a view can be shared as is.
 */
export function AnalyticsPage() {
  const { t } = useTranslation()
  const { session } = useSession()
  const { canSeeJobs } = useRole()
  const companyId = session?.company.id ?? ""
  const [params, setParams] = useSearchParams()
  const asked = Number(params.get("days"))
  const days: Period = isPeriod(asked) ? asked : DEFAULT_PERIOD
  const job = params.get("job") ?? undefined
  const data = useQuery({
    ...analyticsQuery(companyId, days, job),
    enabled: canSeeJobs,
  })
  const jobs = useQuery({ ...jobsQuery(companyId), enabled: canSeeJobs })
  const jobFilter = useId()
  useDocumentTitle(t("analytics.title"))

  const set = (key: "days" | "job", value: string | null) =>
    setParams(
      (current) => {
        if (value === null) current.delete(key)
        else current.set(key, value)
        return current
      },
      { replace: true }
    )

  if (!canSeeJobs) {
    return (
      <p className="text-sm text-muted-foreground">
        {t("analytics.notForRole")}
      </p>
    )
  }

  return (
    <div className="flex flex-col gap-8">
      <header className="flex flex-col gap-2">
        <h1 className="text-[28px] leading-tight font-semibold tracking-[-0.03em]">
          {t("analytics.title")}
        </h1>
        <p className="max-w-2xl text-pretty text-muted-foreground">
          {t("analytics.description")}
        </p>
      </header>

      {/* One row of filters, above everything they scope. */}
      <div
        className="flex flex-wrap items-center gap-x-6 gap-y-3"
        data-print="hide"
      >
        <ToggleGroup
          value={[String(days)]}
          onValueChange={(next) => {
            if (next[0])
              set("days", next[0] === String(DEFAULT_PERIOD) ? null : next[0])
          }}
          aria-label={t("analytics.period")}
          variant="outline"
          size="sm"
          spacing={0}
        >
          {PERIODS.map((option) => (
            <ToggleGroupItem
              key={option}
              value={String(option)}
              className="h-8 px-2.5 text-xs text-muted-foreground data-pressed:bg-secondary data-pressed:text-foreground"
            >
              {t("analytics.lastDays", { count: option })}
            </ToggleGroupItem>
          ))}
        </ToggleGroup>
        {jobs.data ? (
          <div className="flex items-center gap-3">
            <label
              htmlFor={jobFilter}
              className="text-sm text-muted-foreground"
            >
              {t("analytics.job")}
            </label>
            <ChoiceSelect
              id={jobFilter}
              value={job ?? "all"}
              onChange={(value) => set("job", value === "all" ? null : value)}
              choices={[
                { value: "all", label: t("analytics.allJobs") },
                ...jobs.data.map((item) => ({
                  value: item.id,
                  label: item.title,
                })),
              ]}
              className="w-72"
            />
          </div>
        ) : null}
      </div>

      {data.isPending ? (
        <AnalyticsSkeleton />
      ) : data.isError ? (
        <p role="alert" className="text-sm text-destructive">
          {errorMessage(t, data.error)}
        </p>
      ) : (
        // A new period keeps the last figures, dimmed, until the new ones land.
        <div
          className={cn(
            "flex flex-col gap-8 transition-opacity",
            data.isPlaceholderData && "opacity-60"
          )}
          aria-busy={data.isPlaceholderData || undefined}
        >
          <Figures data={data.data} />
          <div className="grid gap-4 lg:grid-cols-2">
            <ChartCard
              title={t("analytics.funnel.title")}
              note={t("analytics.funnel.note")}
              empty={data.data.applications ? undefined : t("analytics.empty")}
              chart={<FunnelChart steps={data.data.funnel} />}
              table={<FunnelTable steps={data.data.funnel} />}
            />
            <ChartCard
              title={t("analytics.stages.title")}
              note={t("analytics.stages.note")}
              empty={
                data.data.stages.some((stage) => stage.n)
                  ? undefined
                  : t("analytics.stages.empty")
              }
              chart={<StageTimesChart stages={data.data.stages} />}
              table={<StageTimesTable stages={data.data.stages} />}
            />
            <ChartCard
              title={t("analytics.sources.title")}
              note={t("analytics.sources.note")}
              empty={
                data.data.sources.length ? undefined : t("analytics.empty")
              }
              legend={<SourcesLegend />}
              chart={<SourcesChart sources={data.data.sources} />}
              table={<SourcesTable sources={data.data.sources} />}
            />
            <ChartCard
              title={t("analytics.formats.title")}
              note={t("analytics.formats.note")}
              empty={
                data.data.formats.some((item) => item.offered)
                  ? undefined
                  : t("analytics.formats.empty")
              }
              chart={<FormatsChart formats={data.data.formats} />}
              table={<FormatsTable formats={data.data.formats} />}
            />
          </div>
          <WaitingList waiting={data.data.waiting} />
        </div>
      )}
    </div>
  )
}

/** The headline numbers, one tile each. */
function Figures({ data }: { data: Analytics }) {
  const { t } = useTranslation()
  const n = useNumbers()
  const hire = data.time_to_hire
  const tiles = [
    {
      label: t("analytics.figures.applications"),
      value: n.whole(data.applications),
      detail: t("analytics.figures.inPeriod", { count: data.period.days }),
    },
    {
      label: t("analytics.figures.hires"),
      value: n.whole(data.hires),
      detail: t("analytics.figures.inPeriod", { count: data.period.days }),
    },
    {
      label: t("analytics.figures.timeToHire"),
      value:
        hire.median_days === null || hire.median_days === undefined
          ? t("analytics.figures.none")
          : t("analytics.days", { value: n.tenth(hire.median_days) }),
      detail:
        hire.p75_days === null || hire.p75_days === undefined
          ? t("analytics.figures.noHires")
          : t("analytics.figures.p75", {
              value: n.tenth(hire.p75_days),
              count: hire.n,
            }),
    },
    {
      label: t("analytics.figures.waiting"),
      value: data.waiting.days
        ? n.whole(data.waiting.count)
        : t("analytics.figures.off"),
      detail: data.waiting.days
        ? t("analytics.figures.waitingFor", { count: data.waiting.days })
        : t("analytics.figures.alertsOff"),
    },
  ]
  return (
    <dl className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
      {tiles.map((tile) => (
        <div
          key={tile.label}
          className="flex flex-col gap-1 rounded-xl border bg-card px-5 py-4"
        >
          <dt className="text-xs text-muted-foreground">{tile.label}</dt>
          <dd className="font-heading text-[28px] leading-tight font-semibold tracking-[-0.03em]">
            {tile.value}
          </dd>
          <dd className="text-xs text-pretty text-faint-foreground">
            {tile.detail}
          </dd>
        </div>
      ))}
    </dl>
  )
}

/** Who's waiting on the team, longest first: the list behind the alerts. */
function WaitingList({ waiting }: { waiting: Waiting }) {
  const { t, i18n } = useTranslation()
  const titleId = useId()
  return (
    <section
      aria-labelledby={titleId}
      className="flex flex-col gap-4 rounded-xl border bg-card p-5"
    >
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="flex min-w-0 flex-col gap-1">
          <h2
            id={titleId}
            className="flex items-center gap-2 font-sans text-sm font-semibold"
          >
            <BellRingIcon aria-hidden="true" className="size-4" />
            {t("analytics.waiting.title")}
          </h2>
          <p className="text-xs text-pretty text-muted-foreground">
            {waiting.days
              ? t("analytics.waiting.note", { count: waiting.days })
              : t("analytics.waiting.off")}
          </p>
        </div>
        {waiting.can_configure ? <AlertDays current={waiting.days} /> : null}
      </div>
      {waiting.days && waiting.items.length === 0 ? (
        <p className="text-sm text-faint-foreground">
          {t("analytics.waiting.none")}
        </p>
      ) : (
        <ul className="flex flex-col divide-y">
          {waiting.items.map((item) => (
            <li
              key={item.application}
              className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 py-2.5"
            >
              <span className="flex min-w-0 flex-col">
                <Link
                  to={`/jobs/${item.job_id}/candidates/${item.application}?tab=emails`}
                  className="w-fit max-w-full rounded-sm text-sm font-medium break-words underline-offset-4 hover:underline focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                >
                  {item.candidate}
                </Link>
                <span className="truncate text-xs text-muted-foreground">
                  {item.job_title}
                </span>
              </span>
              <span className="text-xs text-faint-foreground">
                {t("analytics.waiting.since", {
                  time: relativeTime(item.since, i18n.language),
                })}
              </span>
            </li>
          ))}
        </ul>
      )}
      {waiting.count > waiting.items.length ? (
        <p className="text-xs text-faint-foreground">
          {t("analytics.waiting.more", {
            count: waiting.count - waiting.items.length,
          })}
        </p>
      ) : null}
    </section>
  )
}

/** Admins choose how many days a candidate may wait; 0 turns the alerts off. */
function AlertDays({ current }: { current: number }) {
  const { t } = useTranslation()
  const { session } = useSession()
  const queryClient = useQueryClient()
  const id = useId()
  const [value, setValue] = useState(String(current))
  const save = useMutation({
    mutationFn: (days: number) => saveAlertDays(days),
    onSuccess: () =>
      queryClient.invalidateQueries({
        queryKey: ["analytics", session?.company.id ?? ""],
      }),
  })
  const submit = (event: FormEvent) => {
    event.preventDefault()
    save.mutate(Number(value))
  }
  return (
    <form
      onSubmit={submit}
      className="flex flex-col items-end gap-1"
      data-print="hide"
    >
      <div className="flex items-center gap-2">
        <label htmlFor={id} className="text-xs text-muted-foreground">
          {t("analytics.waiting.limit")}
        </label>
        <Input
          id={id}
          name="days"
          type="number"
          inputMode="numeric"
          autoComplete="off"
          min={0}
          max={60}
          value={value}
          onChange={(event) => setValue(event.target.value)}
          className="h-8 w-16 text-right tabular-nums"
        />
        <Button
          type="submit"
          size="sm"
          variant="outline"
          disabled={save.isPending}
        >
          {save.isPending
            ? t("analytics.waiting.saving")
            : t("analytics.waiting.save")}
        </Button>
      </div>
      <p role="status" className="text-xs text-faint-foreground">
        {save.isError
          ? errorMessage(t, save.error)
          : save.isSuccess
            ? t("analytics.waiting.saved")
            : t("analytics.waiting.limitHint")}
      </p>
    </form>
  )
}

function AnalyticsSkeleton() {
  return (
    <div className="flex flex-col gap-8" aria-hidden="true">
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {[0, 1, 2, 3].map((index) => (
          <Skeleton key={index} className="h-24" />
        ))}
      </div>
      <div className="grid gap-4 lg:grid-cols-2">
        {[0, 1, 2, 3].map((index) => (
          <Skeleton key={index} className="h-56" />
        ))}
      </div>
    </div>
  )
}
