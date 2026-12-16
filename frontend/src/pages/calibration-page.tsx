import { useQuery } from "@tanstack/react-query"
import { ChevronRightIcon } from "lucide-react"
import { useId, useState } from "react"
import { useTranslation } from "react-i18next"
import { Link, useSearchParams } from "react-router"

import {
  calibrationQuery,
  evidenceQuery,
  type Deviation,
  type InterviewerCalibration,
} from "@/api/calibration"
import { errorMessage } from "@/api/errors"
import { jobsQuery } from "@/api/jobs"
import { useRole } from "@/auth/roles"
import { useSession } from "@/auth/session"
import { ChoiceSelect } from "@/components/choice-select"
import { Skeleton } from "@/components/ui/skeleton"
import { useDocumentTitle } from "@/hooks/use-document-title"
import { cn } from "@/lib/utils"

// Scores run 1 to 4: two points either way already says a lot. Beyond, the mark
// stops at the edge and the figure beside it tells the rest.
const DOMAIN = 2
const TICKS = [-2, -1, 0, 1, 2]

function position(value: number) {
  const clamped = Math.max(-DOMAIN, Math.min(DOMAIN, value))
  return ((clamped + DOMAIN) / (2 * DOMAIN)) * 100
}

function tickLabel(value: number, language: string) {
  return new Intl.NumberFormat(language, { signDisplay: "exceptZero" }).format(
    value
  )
}

function signed(value: number, language: string) {
  return new Intl.NumberFormat(language, {
    minimumFractionDigits: 1,
    maximumFractionDigits: 1,
    signDisplay: "exceptZero",
  }).format(value)
}

/**
 * Whether an interviewer scores harder or softer than the rest of the panel,
 * on the same candidates and competencies. A dot per person on one shared axis
 * centred on the panel; the line around it is how sure that is. It informs: no
 * score is ever adjusted.
 */
export function CalibrationPage() {
  const { t } = useTranslation()
  const { session } = useSession()
  const { canSeeJobs } = useRole()
  const companyId = session?.company.id ?? ""
  const [params, setParams] = useSearchParams()
  const job = params.get("job") ?? undefined
  const data = useQuery(calibrationQuery(companyId, job))
  const jobs = useQuery({ ...jobsQuery(companyId), enabled: canSeeJobs })
  const filterId = useId()
  useDocumentTitle(t("calibration.title"))

  return (
    <div className="flex max-w-4xl flex-col gap-8">
      <header className="flex flex-col gap-2">
        <h1 className="text-3xl">{t("calibration.title")}</h1>
        <p className="max-w-2xl text-pretty text-muted-foreground">
          {t("calibration.description", {
            count: data.data?.min_shared ?? 5,
          })}
        </p>
      </header>

      {canSeeJobs && jobs.data ? (
        <div className="flex items-center gap-3">
          <label htmlFor={filterId} className="text-sm text-muted-foreground">
            {t("calibration.job")}
          </label>
          <ChoiceSelect
            id={filterId}
            value={job ?? "all"}
            onChange={(value) =>
              setParams(value === "all" ? {} : { job: value }, {
                replace: true,
              })
            }
            choices={[
              { value: "all", label: t("calibration.allJobs") },
              ...jobs.data.map((item) => ({
                value: item.id,
                label: item.title,
              })),
            ]}
            className="w-72"
          />
        </div>
      ) : null}

      {data.isPending ? (
        <Skeleton className="h-64 w-full" />
      ) : data.isError ? (
        <p role="alert" className="text-sm text-destructive">
          {errorMessage(t, data.error)}
        </p>
      ) : data.data.interviewers.length === 0 ? (
        <p className="rounded-xl border border-dashed px-6 py-10 text-center text-sm text-pretty text-muted-foreground">
          {t("calibration.empty")}
        </p>
      ) : (
        <section
          aria-labelledby={`${filterId}-chart`}
          className="flex flex-col"
        >
          <h2 id={`${filterId}-chart`} className="sr-only">
            {t("calibration.chartLabel")}
          </h2>
          <Axis />
          <ul className="flex flex-col divide-y border-y">
            {data.data.interviewers.map((person) => (
              <Row
                key={person.user_id}
                companyId={companyId}
                job={job}
                person={person}
              />
            ))}
          </ul>
        </section>
      )}
    </div>
  )
}

/**
 * Name, track, figure. On a phone the name and figure share a line and the
 * track takes the full width below, so the shared axis keeps its scale.
 */
const GRID =
  "grid grid-cols-[1fr_auto] items-center gap-x-4 gap-y-2 sm:grid-cols-[minmax(8rem,12rem)_1fr_6.5rem] sm:gap-y-4"
const TRACK_CELL = "max-sm:col-span-2 max-sm:row-start-2"

function Axis() {
  const { t, i18n } = useTranslation()
  return (
    <div aria-hidden="true" className={cn(GRID, "pb-2")}>
      <span className="max-sm:hidden" />
      <div className={cn("flex flex-col gap-1", TRACK_CELL)}>
        <div className="flex justify-between text-xs text-faint-foreground">
          <span>{t("calibration.harder")}</span>
          <span>{t("calibration.panel")}</span>
          <span>{t("calibration.softer")}</span>
        </div>
        <div className="relative h-4">
          {TICKS.map((tick) => (
            <span
              key={tick}
              style={{ left: `${position(tick)}%` }}
              className="absolute -translate-x-1/2 font-mono text-xs text-faint-foreground tabular-nums"
            >
              {tickLabel(tick, i18n.language)}
            </span>
          ))}
        </div>
      </div>
      <span className="max-sm:hidden" />
    </div>
  )
}

/** One deviation on the shared axis: the dot, and the 95% interval around it. */
function Track({ deviation, label }: { deviation: Deviation; label: string }) {
  const { t, i18n } = useTranslation()
  const [hover, setHover] = useState(false)
  const mean = deviation.mean ?? 0
  const low = deviation.low ?? mean
  const high = deviation.high ?? mean
  const detail = t("calibration.tooltip", {
    value: signed(mean, i18n.language),
    low: signed(low, i18n.language),
    high: signed(high, i18n.language),
    count: deviation.n,
  })

  return (
    <div
      tabIndex={0}
      role="img"
      aria-label={`${label}: ${detail}`}
      onPointerEnter={() => setHover(true)}
      onPointerLeave={() => setHover(false)}
      onFocus={() => setHover(true)}
      onBlur={() => setHover(false)}
      className={cn(
        "relative h-8 rounded-sm outline-none focus-visible:ring-2 focus-visible:ring-ring",
        TRACK_CELL
      )}
    >
      {/* Gridlines, then the panel at zero a step stronger. */}
      {TICKS.map((tick) => (
        <span
          key={tick}
          aria-hidden="true"
          style={{ left: `${position(tick)}%` }}
          className={cn(
            "absolute inset-y-1 w-px",
            tick === 0 ? "bg-foreground/35" : "bg-foreground/8"
          )}
        />
      ))}
      <span
        aria-hidden="true"
        style={{
          left: `${position(low)}%`,
          width: `${position(high) - position(low)}%`,
        }}
        className="absolute top-1/2 h-0.5 -translate-y-1/2 rounded-full bg-foreground/45"
      />
      <span
        aria-hidden="true"
        style={{ left: `${position(mean)}%` }}
        className="absolute top-1/2 size-2.5 -translate-x-1/2 -translate-y-1/2 rounded-full bg-foreground ring-2 ring-background"
      />
      {hover ? (
        <span
          role="presentation"
          style={{ left: `${position(mean)}%` }}
          className="pointer-events-none absolute bottom-full z-10 mb-1 -translate-x-1/2 rounded-md border bg-popover px-2 py-1 text-xs whitespace-nowrap text-popover-foreground shadow-md"
        >
          {detail}
        </span>
      ) : null}
    </div>
  )
}

function Figure({ deviation }: { deviation: Deviation }) {
  const { t, i18n } = useTranslation()
  if (deviation.mean === null) return <span />
  const margin =
    deviation.high !== null && deviation.mean !== null
      ? deviation.high - deviation.mean
      : null
  return (
    <span className="flex flex-col items-end">
      <span className="font-mono text-sm tabular-nums">
        {signed(deviation.mean, i18n.language)}
      </span>
      {margin !== null ? (
        <span className="font-mono text-xs text-faint-foreground tabular-nums">
          {t("calibration.margin", {
            value: new Intl.NumberFormat(i18n.language, {
              minimumFractionDigits: 1,
              maximumFractionDigits: 1,
            }).format(margin),
          })}
        </span>
      ) : null}
    </span>
  )
}

function Row({
  companyId,
  job,
  person,
}: {
  companyId: string
  job?: string
  person: InterviewerCalibration
}) {
  const { t } = useTranslation()
  const [open, setOpen] = useState(false)
  const detailId = useId()

  if (!person.deviation) {
    return (
      <li className={cn(GRID, "py-3")}>
        <span className="truncate text-sm font-medium">{person.name}</span>
        <span
          className={cn(
            "text-xs text-pretty text-faint-foreground",
            TRACK_CELL
          )}
        >
          {t("calibration.notEnough", {
            count: person.needed,
            shared: person.shared,
          })}
        </span>
        <span />
      </li>
    )
  }

  return (
    <li className="flex flex-col">
      <div className={cn(GRID, "py-3")}>
        <button
          type="button"
          aria-expanded={open}
          aria-controls={detailId}
          onClick={() => setOpen((value) => !value)}
          className="group -my-0.5 flex min-w-0 items-center gap-1.5 rounded-sm py-0.5 text-left text-sm font-medium focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
        >
          <ChevronRightIcon
            aria-hidden="true"
            className={cn(
              "size-3.5 shrink-0 text-faint-foreground transition-transform duration-150 motion-reduce:transition-none",
              open && "rotate-90"
            )}
          />
          <span className="truncate group-hover:underline group-hover:underline-offset-4">
            {person.name}
          </span>
        </button>
        <Track deviation={person.deviation} label={person.name} />
        <Figure deviation={person.deviation} />
      </div>
      {open ? (
        <div id={detailId} className="flex flex-col gap-5 pb-5">
          <p className="pl-5 text-xs text-faint-foreground">
            {t("calibration.basis", {
              count: person.deviation.n,
              shared: person.shared,
            })}
          </p>
          <ul className="flex flex-col gap-1">
            {person.competencies.map((item) => (
              <li key={item.name} className={GRID}>
                {/* Indented by name only: every track shares the axis above. */}
                <span className="truncate pl-5 text-xs text-muted-foreground">
                  {item.name}
                </span>
                <Track
                  deviation={item.deviation}
                  label={`${person.name}, ${item.name}`}
                />
                <Figure deviation={item.deviation} />
              </li>
            ))}
          </ul>
          <EvidenceTable
            companyId={companyId}
            job={job}
            userId={person.user_id}
            name={person.name}
          />
        </div>
      ) : null}
    </li>
  )
}

/** The scores behind it, each beside the panel's, with a way to open the candidate. */
function EvidenceTable({
  companyId,
  job,
  userId,
  name,
}: {
  companyId: string
  job?: string
  userId: string
  name: string
}) {
  const { t, i18n } = useTranslation()
  const rows = useQuery(evidenceQuery(companyId, userId, job))
  const one = new Intl.NumberFormat(i18n.language, {
    minimumFractionDigits: 1,
    maximumFractionDigits: 1,
  })

  if (rows.isPending) return <Skeleton className="h-24 w-full" />
  if (rows.isError) {
    return (
      <p role="alert" className="text-sm text-destructive">
        {errorMessage(t, rows.error)}
      </p>
    )
  }
  return (
    <div className="max-h-80 overflow-auto rounded-lg border">
      <table className="w-full text-sm">
        <caption className="sr-only">
          {t("calibration.evidenceCaption", { name })}
        </caption>
        <thead className="sticky top-0 bg-card text-xs text-muted-foreground max-sm:sr-only">
          <tr className="text-left">
            <th scope="col" className="px-3 py-2 font-medium">
              {t("calibration.candidate")}
            </th>
            <th scope="col" className="px-3 py-2 font-medium">
              {t("calibration.competency")}
            </th>
            <th scope="col" className="px-3 py-2 text-right font-medium">
              {t("calibration.theirScore")}
            </th>
            <th scope="col" className="px-3 py-2 text-right font-medium">
              {t("calibration.panelScore")}
            </th>
            <th scope="col" className="px-3 py-2 text-right font-medium">
              {t("calibration.difference")}
            </th>
          </tr>
        </thead>
        <tbody className="divide-y">
          {rows.data.map((row) => (
            <tr
              key={`${row.scorecard_id}-${row.competency}`}
              className="max-sm:grid max-sm:grid-cols-[minmax(0,1fr)_auto] max-sm:gap-x-3 max-sm:px-3 max-sm:py-2.5 max-sm:*:p-0"
            >
              <td className="px-3 py-2">
                <Link
                  to={`/jobs/${row.job_id}/candidates/${row.application_id}?tab=interviews`}
                  className="rounded-sm underline-offset-4 hover:underline focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                >
                  {row.candidate}
                </Link>
                <span className="block text-xs text-faint-foreground">
                  {row.job_title}
                </span>
              </td>
              <td className="px-3 py-2 text-muted-foreground max-sm:col-start-1 max-sm:text-xs">
                {row.competency}
              </td>
              <td className="px-3 py-2 text-right font-mono tabular-nums max-sm:hidden">
                {row.score}
              </td>
              <td className="px-3 py-2 text-right font-mono tabular-nums max-sm:hidden">
                {one.format(row.consensus)}
              </td>
              {/* On a phone the two scores sit under the difference they make. */}
              <td className="px-3 py-2 text-right font-mono tabular-nums max-sm:col-start-2 max-sm:row-span-2 max-sm:row-start-1">
                {signed(row.difference, i18n.language)}
                <span className="block font-sans text-xs text-faint-foreground sm:hidden">
                  {t("calibration.scoreVsPanel", {
                    score: row.score,
                    panel: one.format(row.consensus),
                  })}
                </span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
