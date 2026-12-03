import { TableIcon, ChartColumnIcon } from "lucide-react"
import { useId, useState, type ReactNode } from "react"
import { useTranslation } from "react-i18next"

import type {
  FormatResult,
  FunnelStep,
  SourceResult,
  StageTime,
} from "@/api/analytics"
import type { StageKind } from "@/api/jobs"
import { Button } from "@/components/ui/button"
import { cn } from "@/lib/utils"

/** Numbers and shares in the reader's language. */
export function useNumbers() {
  const { i18n } = useTranslation()
  const whole = new Intl.NumberFormat(i18n.language)
  const tenth = new Intl.NumberFormat(i18n.language, {
    minimumFractionDigits: 1,
    maximumFractionDigits: 1,
  })
  const share = new Intl.NumberFormat(i18n.language, {
    style: "percent",
    maximumFractionDigits: 0,
  })
  return {
    whole: (value: number) => whole.format(value),
    tenth: (value: number) => tenth.format(value),
    share: (value: number) => share.format(value),
  }
}

/**
 * A chart and its data table, the same figures twice. The table is always there
 * for screen readers; anyone can switch to it on screen. The drawing is for the
 * eye only, so it's hidden from assistive technology and never focusable.
 */
export function ChartCard({
  title,
  note,
  empty,
  chart,
  table,
  legend,
}: {
  title: string
  note: string
  /** Nothing to draw: said instead of an empty chart. */
  empty?: string
  chart: ReactNode
  table: ReactNode
  legend?: ReactNode
}) {
  const { t } = useTranslation()
  const [asTable, setAsTable] = useState(false)
  const titleId = useId()
  return (
    <figure
      aria-labelledby={titleId}
      className="flex min-w-0 flex-col gap-4 rounded-xl border bg-card p-5"
    >
      <figcaption className="flex items-start justify-between gap-4">
        <div className="flex min-w-0 flex-col gap-1">
          <h2 id={titleId} className="font-sans text-sm font-semibold">
            {title}
          </h2>
          <p className="text-xs text-pretty text-muted-foreground">{note}</p>
        </div>
        {empty ? null : (
          <Button
            variant="ghost"
            size="xs"
            className="shrink-0 text-muted-foreground"
            aria-pressed={asTable}
            onClick={() => setAsTable((current) => !current)}
            data-print="hide"
          >
            {asTable ? (
              <ChartColumnIcon data-icon="inline-start" aria-hidden="true" />
            ) : (
              <TableIcon data-icon="inline-start" aria-hidden="true" />
            )}
            {asTable ? t("analytics.showChart") : t("analytics.showTable")}
          </Button>
        )}
      </figcaption>
      {empty ? (
        <p className="py-6 text-center text-sm text-pretty text-faint-foreground">
          {empty}
        </p>
      ) : (
        <>
          {asTable ? null : (
            <div aria-hidden="true" className="flex flex-col gap-3">
              {legend}
              {chart}
            </div>
          )}
          <div className={asTable ? "overflow-x-auto" : "sr-only"}>{table}</div>
        </>
      )}
    </figure>
  )
}

/** A data table in the chart's own voice: plain, right-aligned figures. */
export function DataTable({
  caption,
  head,
  rows,
}: {
  caption: string
  head: string[]
  rows: (string | number)[][]
}) {
  return (
    <table className="w-full text-sm">
      <caption className="sr-only">{caption}</caption>
      <thead>
        <tr className="border-b text-xs text-muted-foreground">
          {head.map((cell, index) => (
            <th
              key={cell}
              scope="col"
              className={cn(
                "py-2 font-medium",
                index === 0 ? "text-left" : "text-right"
              )}
            >
              {cell}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {rows.map((row) => (
          <tr key={String(row[0])} className="border-b last:border-0">
            {row.map((cell, index) =>
              index === 0 ? (
                <th
                  key={index}
                  scope="row"
                  className="py-2 text-left font-normal"
                >
                  {cell}
                </th>
              ) : (
                <td key={index} className="py-2 text-right tabular-nums">
                  {cell}
                </td>
              )
            )}
          </tr>
        ))}
      </tbody>
    </table>
  )
}

/** The value a hovered mark stands for, above it. Enhances; the table has it too. */
function Hover({ children, at }: { children: ReactNode; at: number }) {
  return (
    <span
      role="presentation"
      style={{ left: `${Math.min(Math.max(at, 8), 92)}%` }}
      className="pointer-events-none absolute bottom-full z-10 mb-1.5 -translate-x-1/2 rounded-md border bg-popover px-2 py-1 text-xs whitespace-nowrap text-popover-foreground shadow-md"
    >
      {children}
    </span>
  )
}

/** A thin bar from a square baseline to a rounded end, as wide as its share. */
function Bar({ share, className }: { share: number; className?: string }) {
  return (
    <span
      style={{ width: `${Math.max(0, Math.min(1, share)) * 100}%` }}
      className={cn("absolute inset-y-0 left-0 rounded-e-[4px]", className)}
    />
  )
}

const ROW =
  "grid grid-cols-[1fr_auto] items-center gap-x-3 gap-y-1.5 sm:grid-cols-[minmax(5rem,8.5rem)_1fr_auto]"

export function FunnelChart({ steps }: { steps: FunnelStep[] }) {
  const { t } = useTranslation()
  const n = useNumbers()
  const [hover, setHover] = useState<string | null>(null)
  const top = Math.max(1, ...steps.map((step) => step.reached))
  return (
    <ol className="flex flex-col gap-2.5">
      {steps.map((step) => (
        <li
          key={step.kind}
          className={ROW}
          onPointerEnter={() => setHover(step.kind)}
          onPointerLeave={() => setHover(null)}
        >
          <span className="truncate text-sm text-muted-foreground">
            {t(`stages.${step.kind as StageKind}`)}
          </span>
          <span className="relative h-2.5 max-sm:order-last max-sm:col-span-2">
            <span className="absolute inset-0 rounded-e-[4px] bg-foreground/6" />
            <Bar
              share={step.reached / top}
              className={
                hover === step.kind ? "bg-foreground" : "bg-foreground/75"
              }
            />
            {hover === step.kind ? (
              <Hover at={(step.reached / top) * 100}>
                {t("analytics.funnel.tooltip", {
                  count: step.reached,
                  value: n.whole(step.reached),
                })}
              </Hover>
            ) : null}
          </span>
          <span className="flex w-24 items-baseline justify-end gap-2 text-sm tabular-nums">
            <span className="font-medium">{n.whole(step.reached)}</span>
            <span className="w-10 text-right text-xs text-faint-foreground">
              {step.conversion === null || step.conversion === undefined
                ? ""
                : n.share(step.conversion)}
            </span>
          </span>
        </li>
      ))}
    </ol>
  )
}

export function FunnelTable({ steps }: { steps: FunnelStep[] }) {
  const { t } = useTranslation()
  const n = useNumbers()
  return (
    <DataTable
      caption={t("analytics.funnel.title")}
      head={[
        t("analytics.columns.stage"),
        t("analytics.columns.reached"),
        t("analytics.columns.conversion"),
      ]}
      rows={steps.map((step) => [
        t(`stages.${step.kind as StageKind}`),
        n.whole(step.reached),
        step.conversion === null || step.conversion === undefined
          ? "—"
          : n.share(step.conversion),
      ])}
    />
  )
}

/** A clean top for the days axis: 1, 2, 5 or 10 times a power of ten. */
function niceCeiling(value: number) {
  if (value <= 0) return 1
  const power = 10 ** Math.floor(Math.log10(value))
  const step = [1, 2, 5, 10].find((m) => m * power >= value) ?? 10
  return step * power
}

/**
 * How long candidates spend in each stage: the dot is the median, the line runs
 * on to the 75th percentile, all on one days axis.
 */
export function StageTimesChart({ stages }: { stages: StageTime[] }) {
  const { t } = useTranslation()
  const n = useNumbers()
  const [hover, setHover] = useState<string | null>(null)
  const top = niceCeiling(Math.max(...stages.map((s) => s.p75_days ?? 0)))
  const at = (days: number) => (days / top) * 100
  return (
    <div className="flex flex-col gap-1">
      <ol className="flex flex-col gap-2.5">
        {stages.map((stage) => {
          const median = stage.median_days
          const p75 = stage.p75_days ?? median
          return (
            <li
              key={stage.kind}
              className={ROW}
              onPointerEnter={() => setHover(stage.kind)}
              onPointerLeave={() => setHover(null)}
            >
              <span className="truncate text-sm text-muted-foreground">
                {t(`stages.${stage.kind as StageKind}`)}
              </span>
              <span className="relative h-4 max-sm:order-last max-sm:col-span-2">
                {[0, 0.5, 1].map((tick) => (
                  <span
                    key={tick}
                    style={{ left: `${tick * 100}%` }}
                    className="absolute inset-y-0 w-px bg-foreground/8"
                  />
                ))}
                {median === null || median === undefined ? null : (
                  <>
                    <span
                      style={{
                        left: `${at(median)}%`,
                        width: `${at(p75 ?? median) - at(median)}%`,
                      }}
                      className="absolute top-1/2 h-0.5 -translate-y-1/2 rounded-full bg-foreground/45"
                    />
                    <span
                      style={{ left: `${at(p75 ?? median)}%` }}
                      className="absolute top-1/2 h-2 w-px -translate-y-1/2 bg-foreground/60"
                    />
                    <span
                      style={{ left: `${at(median)}%` }}
                      className={cn(
                        "absolute top-1/2 size-2.5 -translate-x-1/2 -translate-y-1/2 rounded-full ring-2 ring-card",
                        hover === stage.kind ? "bg-primary" : "bg-foreground"
                      )}
                    />
                    {hover === stage.kind ? (
                      <Hover at={at(median)}>
                        {t("analytics.stages.tooltip", {
                          median: n.tenth(median),
                          p75: n.tenth(p75 ?? median),
                          count: stage.n,
                        })}
                      </Hover>
                    ) : null}
                  </>
                )}
              </span>
              <span className="w-24 text-right text-sm tabular-nums">
                {median === null || median === undefined ? (
                  <span className="text-faint-foreground">
                    {t("analytics.figures.none")}
                  </span>
                ) : (
                  <>
                    <span className="font-medium">
                      {t("analytics.days", { value: n.tenth(median) })}
                    </span>
                    <span className="ml-1.5 text-xs text-faint-foreground">
                      {n.tenth(p75 ?? median)}
                    </span>
                  </>
                )}
              </span>
            </li>
          )
        })}
      </ol>
      <div className={ROW}>
        <span className="max-sm:hidden" />
        <span className="relative h-4 text-[11px] text-faint-foreground tabular-nums max-sm:col-span-2">
          {[0, top / 2, top].map((tick, index) => (
            <span
              key={tick}
              style={{ left: `${(tick / top) * 100}%` }}
              className={cn(
                "absolute top-0.5 whitespace-nowrap",
                index === 0
                  ? ""
                  : index === 2
                    ? "-translate-x-full"
                    : "-translate-x-1/2"
              )}
            >
              {t("analytics.days", { value: n.whole(tick) })}
            </span>
          ))}
        </span>
        <span className="w-24 max-sm:hidden" />
      </div>
    </div>
  )
}

export function StageTimesTable({ stages }: { stages: StageTime[] }) {
  const { t } = useTranslation()
  const n = useNumbers()
  const days = (value: number | null | undefined) =>
    value === null || value === undefined
      ? "—"
      : t("analytics.days", { value: n.tenth(value) })
  return (
    <DataTable
      caption={t("analytics.stages.title")}
      head={[
        t("analytics.columns.stage"),
        t("analytics.columns.median"),
        t("analytics.columns.p75"),
        t("analytics.columns.visits"),
      ]}
      rows={stages.map((stage) => [
        t(`stages.${stage.kind as StageKind}`),
        days(stage.median_days),
        days(stage.p75_days),
        n.whole(stage.n),
      ])}
    />
  )
}

/** Three nested measures of the same people, inked from light to dark. */
const SOURCE_LAYERS = [
  { key: "applications", ink: "bg-foreground/15" },
  { key: "interviews", ink: "bg-foreground/40" },
  { key: "hires", ink: "bg-foreground/85" },
] as const

export function SourcesLegend() {
  const { t } = useTranslation()
  return (
    <ul className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
      {SOURCE_LAYERS.map((layer) => (
        <li key={layer.key} className="flex items-center gap-1.5">
          <span className={cn("h-2 w-3 rounded-[2px]", layer.ink)} />
          {t(`analytics.columns.${layer.key}`)}
        </li>
      ))}
    </ul>
  )
}

export function SourcesChart({ sources }: { sources: SourceResult[] }) {
  const { t } = useTranslation()
  const n = useNumbers()
  const [hover, setHover] = useState<string | null>(null)
  const top = Math.max(1, ...sources.map((s) => s.applications))
  return (
    <ol className="flex flex-col gap-2.5">
      {sources.map((source) => (
        <li
          key={source.source}
          className={ROW}
          onPointerEnter={() => setHover(source.source)}
          onPointerLeave={() => setHover(null)}
        >
          <span className="truncate text-sm text-muted-foreground">
            {t(`analytics.sources.${source.source}`)}
          </span>
          <span className="relative h-2.5 max-sm:order-last max-sm:col-span-2">
            {SOURCE_LAYERS.map((layer) => (
              <Bar
                key={layer.key}
                share={source[layer.key] / top}
                className={layer.ink}
              />
            ))}
            {hover === source.source ? (
              <Hover at={(source.applications / top) * 100}>
                {t("analytics.sources.tooltip", {
                  applications: n.whole(source.applications),
                  interviews: n.whole(source.interviews),
                  hires: n.whole(source.hires),
                })}
              </Hover>
            ) : null}
          </span>
          <span className="w-24 text-right text-sm tabular-nums">
            <span className="font-medium">{n.whole(source.hires)}</span>
            <span className="ml-1 text-xs text-faint-foreground">
              {t("analytics.outOf", { value: n.whole(source.applications) })}
            </span>
          </span>
        </li>
      ))}
    </ol>
  )
}

export function SourcesTable({ sources }: { sources: SourceResult[] }) {
  const { t } = useTranslation()
  const n = useNumbers()
  return (
    <DataTable
      caption={t("analytics.sources.title")}
      head={[
        t("analytics.columns.source"),
        t("analytics.columns.applications"),
        t("analytics.columns.interviews"),
        t("analytics.columns.hires"),
        t("analytics.columns.hireRate"),
      ]}
      rows={sources.map((source) => [
        t(`analytics.sources.${source.source}`),
        n.whole(source.applications),
        n.whole(source.interviews),
        n.whole(source.hires),
        source.applications ? n.share(source.hires / source.applications) : "—",
      ])}
    />
  )
}

/** Of the questions that allowed each format, the share answered: a meter each. */
export function FormatsChart({ formats }: { formats: FormatResult[] }) {
  const { t } = useTranslation()
  const n = useNumbers()
  const [hover, setHover] = useState<string | null>(null)
  return (
    <ol className="flex flex-col gap-2.5">
      {formats.map((item) => {
        const rate = item.offered ? item.answered / item.offered : null
        return (
          <li
            key={item.format}
            className={ROW}
            onPointerEnter={() => setHover(item.format)}
            onPointerLeave={() => setHover(null)}
          >
            <span className="truncate text-sm text-muted-foreground">
              {t(`answers.format.${item.format}`)}
            </span>
            <span className="relative h-2.5 max-sm:order-last max-sm:col-span-2">
              <span className="absolute inset-0 rounded-[4px] bg-foreground/6" />
              {rate === null ? null : (
                <Bar
                  share={rate}
                  className={
                    hover === item.format ? "bg-foreground" : "bg-foreground/75"
                  }
                />
              )}
              {hover === item.format && rate !== null ? (
                <Hover at={rate * 100}>
                  {t("analytics.formats.tooltip", {
                    answered: n.whole(item.answered),
                    offered: n.whole(item.offered),
                    chosen: n.whole(item.chosen),
                  })}
                </Hover>
              ) : null}
            </span>
            <span className="w-24 text-right text-sm tabular-nums">
              {rate === null ? (
                <span className="text-xs text-faint-foreground">
                  {t("analytics.formats.notAsked")}
                </span>
              ) : (
                <>
                  <span className="font-medium">{n.share(rate)}</span>
                  <span className="ml-1.5 text-xs text-faint-foreground">
                    {t("analytics.ofTotal", {
                      value: n.whole(item.answered),
                      total: n.whole(item.offered),
                    })}
                  </span>
                </>
              )}
            </span>
          </li>
        )
      })}
    </ol>
  )
}

export function FormatsTable({ formats }: { formats: FormatResult[] }) {
  const { t } = useTranslation()
  const n = useNumbers()
  return (
    <DataTable
      caption={t("analytics.formats.title")}
      head={[
        t("analytics.columns.format"),
        t("analytics.columns.offered"),
        t("analytics.columns.answered"),
        t("analytics.columns.responseRate"),
        t("analytics.columns.chosen"),
      ]}
      rows={formats.map((item) => [
        t(`answers.format.${item.format}`),
        n.whole(item.offered),
        n.whole(item.answered),
        item.offered ? n.share(item.answered / item.offered) : "—",
        n.whole(item.chosen),
      ])}
    />
  )
}
