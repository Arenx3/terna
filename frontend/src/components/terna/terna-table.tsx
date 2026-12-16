import {
  ArrowLeftIcon,
  ArrowRightIcon,
  EyeOffIcon,
  FilmIcon,
  PlusIcon,
  ScissorsIcon,
  XIcon,
} from "lucide-react"
import { useId, useState, type ReactNode } from "react"
import { useTranslation } from "react-i18next"
import { Link } from "react-router"

import type { JobApplication } from "@/api/applications"
import type { StageKind } from "@/api/jobs"
import type { Recommendation } from "@/api/scorecards"
import type { RequirementResult } from "@/api/screening"
import {
  MAX_CLIPS,
  type ClipSummary,
  type CompetencySummary,
  type Finalist,
  type Shortlist,
} from "@/api/shortlists"
import { useStageLabel } from "@/components/jobs/stages-editor"
import { VerdictGlyph } from "@/components/profile/screening-view"
import { ScoreSteps } from "@/components/scorecards/panel-scorecards"
import { MarkedText } from "@/components/screening/marked-text"
import { VerdictMeter } from "@/components/screening/verdict-meter"
import {
  AlertDialog,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog"
import { PersonAvatar } from "@/components/person-avatar"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  DropdownMenu,
  DropdownMenuCheckboxItem,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { Textarea } from "@/components/ui/textarea"
import { clockTime } from "@/lib/format"
import { cn } from "@/lib/utils"

/** What the editor can do to the terna; absent when it's read-only. */
export type TernaEdits = {
  candidates: JobApplication[]
  busy: boolean
  add: (applicationId: number) => void
  remove: (applicationId: number) => void
  move: (applicationId: number, by: -1 | 1) => void
  note: (applicationId: number, note: string) => void
  clips: (applicationId: number, clips: string[]) => void
}

const LEANING: Record<Recommendation, string> = {
  strong_yes: "text-success",
  yes: "text-success",
  no: "text-destructive",
  strong_no: "text-destructive",
}

/**
 * The terna side by side: one column per finalist, one row per thing they're
 * compared on. Every verdict sits with the lines of the résumé behind it, every
 * average with each score and its written reason: nothing to take on trust.
 */
export function TernaTable({
  data,
  edits,
}: {
  data: Shortlist
  edits?: TernaEdits
}) {
  const { t } = useTranslation()
  const finalists = data.finalists
  const slots = edits ? Math.max(0, data.max_finalists - finalists.length) : 0
  const columns = finalists.length + slots
  const chosen = data.decision?.chosen ?? null
  const requirements = finalists[0]?.screening.requirements ?? []
  const competencies = [
    ...new Set([
      ...data.competencies,
      ...finalists.flatMap((f) => f.scorecards.competencies.map((c) => c.name)),
    ]),
  ]
  const dim = (finalist: Finalist) =>
    chosen !== null && finalist.application !== chosen

  const row = (
    label: ReactNode,
    cell: (finalist: Finalist) => ReactNode,
    hint?: ReactNode,
    key?: string | number
  ) => (
    <tr key={key} className="border-t align-top">
      <th
        scope="row"
        className="sticky left-0 z-[1] w-36 bg-background py-3 pr-4 text-left text-sm font-medium text-pretty sm:w-52 print:static"
      >
        {label}
        {hint ? (
          <span className="mt-0.5 block text-xs font-normal text-faint-foreground">
            {hint}
          </span>
        ) : null}
      </th>
      {finalists.map((finalist) => (
        <td
          key={finalist.application}
          className={cn(
            "min-w-64 px-4 py-3 transition-opacity",
            dim(finalist) && "opacity-60 print:opacity-100"
          )}
        >
          {cell(finalist)}
        </td>
      ))}
      {Array.from({ length: slots }, (_, index) => (
        <td key={`slot-${index}`} className="min-w-64 px-4 py-3" />
      ))}
    </tr>
  )

  return (
    <div className="relative -mx-6 overflow-x-auto px-6 lg:-mx-10 lg:px-10 print:mx-0 print:overflow-visible print:px-0">
      <table className="w-full min-w-[57rem] table-fixed border-collapse text-sm sm:min-w-[61rem] print:min-w-0">
        <caption className="sr-only">
          {t("terna.caption", { count: finalists.length })}
        </caption>
        <thead>
          <tr className="align-bottom">
            <td className="sticky left-0 z-[1] w-36 bg-background sm:w-52" />
            {finalists.map((finalist, index) => (
              <th
                key={finalist.application}
                scope="col"
                className={cn(
                  "min-w-64 px-4 pb-4 text-left font-normal",
                  dim(finalist) && "opacity-60 print:opacity-100"
                )}
              >
                <FinalistHeader
                  finalist={finalist}
                  index={index}
                  total={finalists.length}
                  chosen={finalist.application === chosen}
                  edits={edits}
                />
              </th>
            ))}
            {Array.from({ length: slots }, (_, index) => (
              <th
                key={`slot-${index}`}
                scope="col"
                className="min-w-64 px-4 pb-4 text-left font-normal"
              >
                {index === 0 && edits ? (
                  <AddFinalist data={data} edits={edits} />
                ) : (
                  <span className="sr-only">{t("terna.emptySlot")}</span>
                )}
              </th>
            ))}
          </tr>
        </thead>

        <Section title={t("terna.sections.screening")} columns={columns}>
          {row(t("terna.screening.summary"), (finalist) => (
            <ScreeningSummary finalist={finalist} />
          ))}
          {requirements.map((requirement) =>
            row(
              requirement.text,
              (finalist) => (
                <RequirementCell
                  item={finalist.screening.requirements.find(
                    (r) => r.id === requirement.id
                  )}
                />
              ),
              t(`screening.group.${requirement.kind as "must" | "nice"}`),
              requirement.id
            )
          )}
        </Section>

        <Section title={t("terna.sections.scorecards")} columns={columns}>
          {row(t("terna.scorecards.recommendations"), (finalist) => (
            <Recommendations finalist={finalist} />
          ))}
          {competencies.map((name) =>
            row(
              name,
              (finalist) =>
                finalist.scorecards.owed ? null : (
                  <CompetencyCell
                    summary={finalist.scorecards.competencies.find(
                      (c) => c.name === name
                    )}
                  />
                ),
              undefined,
              name
            )
          )}
        </Section>

        <Section title={t("terna.sections.clips")} columns={columns}>
          {row(t("terna.clips.label"), (finalist) => (
            <Clips finalist={finalist} edits={edits} />
          ))}
        </Section>

        <Section title={t("terna.sections.note")} columns={columns}>
          {row(t("terna.note.label"), (finalist) => (
            <Note finalist={finalist} edits={edits} />
          ))}
        </Section>
      </table>
    </div>
  )
}

function Section({
  title,
  columns,
  children,
}: {
  title: string
  columns: number
  children: ReactNode
}) {
  return (
    <tbody className="break-inside-avoid-page">
      <tr>
        <th
          scope="colgroup"
          colSpan={columns + 1}
          className="pt-8 pb-2 text-left font-sans text-xs font-medium tracking-wider text-muted-foreground uppercase"
        >
          {title}
        </th>
      </tr>
      {children}
    </tbody>
  )
}

function FinalistHeader({
  finalist,
  index,
  total,
  chosen,
  edits,
}: {
  finalist: Finalist
  index: number
  total: number
  chosen: boolean
  edits?: TernaEdits
}) {
  const { t, i18n } = useTranslation()
  const stageLabel = useStageLabel()
  const [removing, setRemoving] = useState(false)
  const name = finalist.candidate
  return (
    <div className="flex flex-col gap-2 border-t-2 border-foreground pt-3">
      <div className="flex items-center justify-between gap-2">
        <span className="font-mono text-xs text-faint-foreground tabular-nums">
          {new Intl.NumberFormat(i18n.language, {
            minimumIntegerDigits: 2,
          }).format(index + 1)}
        </span>
        {edits ? (
          <span className="flex items-center" data-print="hide">
            <Button
              variant="ghost"
              size="icon-xs"
              disabled={edits.busy || index === 0}
              aria-label={t("terna.edit.left", { name })}
              onClick={() => edits.move(finalist.application, -1)}
            >
              <ArrowLeftIcon aria-hidden="true" />
            </Button>
            <Button
              variant="ghost"
              size="icon-xs"
              disabled={edits.busy || index === total - 1}
              aria-label={t("terna.edit.right", { name })}
              onClick={() => edits.move(finalist.application, 1)}
            >
              <ArrowRightIcon aria-hidden="true" />
            </Button>
            <Button
              variant="ghost"
              size="icon-xs"
              disabled={edits.busy}
              aria-label={t("terna.edit.remove", { name })}
              onClick={() => setRemoving(true)}
            >
              <XIcon aria-hidden="true" />
            </Button>
            <AlertDialog open={removing} onOpenChange={setRemoving}>
              <AlertDialogContent>
                <AlertDialogHeader>
                  <AlertDialogTitle>
                    {t("terna.edit.removeTitle", { name })}
                  </AlertDialogTitle>
                  <AlertDialogDescription>
                    {t("terna.edit.removeHint")}
                  </AlertDialogDescription>
                </AlertDialogHeader>
                <AlertDialogFooter>
                  <AlertDialogCancel>{t("terna.edit.keep")}</AlertDialogCancel>
                  <Button
                    variant="destructive"
                    onClick={() => {
                      setRemoving(false)
                      edits.remove(finalist.application)
                    }}
                  >
                    {t("terna.edit.removeConfirm")}
                  </Button>
                </AlertDialogFooter>
              </AlertDialogContent>
            </AlertDialog>
          </span>
        ) : null}
      </div>
      <div className="flex items-start gap-3">
        <PersonAvatar name={name} size={40} anonymous={finalist.hidden} />
        <div className="flex min-w-0 flex-col gap-1">
          <Link
            to={`/applications/${finalist.application}`}
            className="-my-0.5 w-fit max-w-full rounded-sm py-0.5 font-heading text-lg leading-tight font-semibold tracking-[-0.02em] text-balance break-words underline-offset-4 hover:underline focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
          >
            <span className={cn(chosen && "marker")}>{name}</span>
          </Link>
          <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground">
            {chosen ? (
              <Badge variant="success" className="h-5 px-1.5 text-xs">
                {t("terna.decision.chosenBadge")}
              </Badge>
            ) : null}
            <span>
              {stageLabel({
                name: finalist.stage.name,
                kind: finalist.stage.kind as StageKind,
              })}
            </span>
            {!finalist.in_process ? (
              <span className="text-destructive">
                {t("terna.outOfProcess")}
              </span>
            ) : null}
            {finalist.hidden ? (
              <span className="inline-flex items-center gap-1">
                <EyeOffIcon aria-hidden="true" className="size-3" />
                {t("terna.blind")}
              </span>
            ) : null}
          </p>
        </div>
      </div>
    </div>
  )
}

function AddFinalist({ data, edits }: { data: Shortlist; edits: TernaEdits }) {
  const { t } = useTranslation()
  const stageLabel = useStageLabel()
  const taken = new Set(data.finalists.map((f) => f.application))
  const options = edits.candidates.filter(
    (candidate) =>
      !taken.has(candidate.id) &&
      candidate.stage.kind !== "hired" &&
      candidate.stage.kind !== "rejected"
  )
  return (
    <div
      className="flex min-h-24 flex-col items-start justify-center gap-2 rounded-lg border border-dashed px-4 py-3"
      data-print="hide"
    >
      <p className="text-xs text-pretty text-muted-foreground">
        {t("terna.edit.slotHint", {
          count: data.max_finalists - data.finalists.length,
        })}
      </p>
      <DropdownMenu>
        <DropdownMenuTrigger
          render={
            <Button
              variant="outline"
              size="sm"
              disabled={edits.busy || options.length === 0}
            >
              <PlusIcon data-icon="inline-start" aria-hidden="true" />
              {t("terna.edit.add")}
            </Button>
          }
        />
        <DropdownMenuContent align="start" className="max-h-80 min-w-64">
          <DropdownMenuGroup>
            <DropdownMenuLabel>{t("terna.edit.inProcess")}</DropdownMenuLabel>
            {options.map((candidate) => (
              <DropdownMenuItem
                key={candidate.id}
                onClick={() => edits.add(candidate.id)}
                className="flex items-baseline justify-between gap-4"
              >
                <span className="truncate">
                  {candidate.candidate.full_name}
                </span>
                <span className="shrink-0 text-xs text-faint-foreground">
                  {stageLabel(candidate.stage)}
                </span>
              </DropdownMenuItem>
            ))}
          </DropdownMenuGroup>
        </DropdownMenuContent>
      </DropdownMenu>
      {options.length === 0 ? (
        <p className="text-xs text-faint-foreground">
          {t("terna.edit.nobodyLeft")}
        </p>
      ) : null}
    </div>
  )
}

function ScreeningSummary({ finalist }: { finalist: Finalist }) {
  const { t } = useTranslation()
  const data = finalist.screening
  if (data.status !== "ready") {
    return (
      <p className="text-sm text-faint-foreground">
        {t("terna.screening.notReady")}
      </p>
    )
  }
  return (
    <div className="flex flex-col gap-2">
      <p className="flex items-baseline gap-2">
        <span className="font-heading text-xl leading-none font-semibold tabular-nums">
          {t("screening.ofTotal", {
            meets: data.must_meets,
            total: data.must_total,
          })}
        </span>
        <span className="text-xs text-muted-foreground">
          {t("screening.mustMet", { count: data.must_total })}
        </span>
      </p>
      <VerdictMeter counts={data} />
      {data.nice_total ? (
        <p className="text-xs text-muted-foreground tabular-nums">
          {t("screening.niceMet", {
            meets: data.nice_meets,
            count: data.nice_total,
          })}
        </p>
      ) : null}
    </div>
  )
}

function RequirementCell({ item }: { item?: RequirementResult }) {
  const { t } = useTranslation()
  if (!item) return null
  const verdict = item.verdict
  const shown = item.evidence.slice(0, 2)
  const more = item.evidence.length - shown.length
  return (
    <div className="grid grid-cols-[1rem_1fr] gap-x-2.5 gap-y-1.5">
      <VerdictGlyph verdict={verdict} />
      <p
        className={cn(
          "text-sm",
          verdict === "meets" ? "font-medium" : "text-muted-foreground"
        )}
      >
        {verdict
          ? t(`screening.verdict.${verdict}`)
          : t("screening.verdict.pending")}
        {item.override ? (
          <span className="ml-1.5 rounded-md border border-primary-edge/60 px-1 text-xs text-foreground">
            {t("screening.override.corrected")}
          </span>
        ) : null}
      </p>
      {item.override ? (
        <p className="col-start-2 text-xs text-pretty text-muted-foreground">
          {t("terna.screening.correctedBy", {
            name: item.override.by.name,
            reason: item.override.reason,
          })}
        </p>
      ) : null}
      {shown.length ? (
        <ul className="col-start-2 flex flex-col gap-1.5">
          {shown.map((evidence) => (
            <li
              key={evidence.passage.id}
              className="line-clamp-3 border-l-2 border-border pl-2.5 text-xs/relaxed text-pretty text-muted-foreground print:line-clamp-none"
            >
              <MarkedText text={evidence.passage.text} spans={evidence.spans} />
            </li>
          ))}
          {more > 0 ? (
            <li className="text-xs text-faint-foreground">
              {t("terna.screening.more", { count: more })}
            </li>
          ) : null}
        </ul>
      ) : null}
    </div>
  )
}

function Recommendations({ finalist }: { finalist: Finalist }) {
  const { t } = useTranslation()
  const cards = finalist.scorecards
  if (cards.owed) {
    return (
      <p className="flex items-start gap-2 text-xs text-pretty text-muted-foreground">
        <EyeOffIcon aria-hidden="true" className="mt-0.5 size-3.5 shrink-0" />
        {t("terna.scorecards.owed")}
      </p>
    )
  }
  if (cards.sent === 0) {
    return (
      <p className="text-sm text-faint-foreground">
        {t("terna.scorecards.none")}
      </p>
    )
  }
  return (
    <ul className="flex flex-col gap-1">
      {cards.recommendations.map((leaning) => (
        <li
          key={leaning.interviewer_name}
          className="flex items-baseline justify-between gap-3 text-sm"
        >
          <span className="min-w-0 truncate text-muted-foreground">
            {leaning.interviewer_name}
          </span>
          <span
            className={cn(
              "shrink-0 text-xs font-medium",
              LEANING[leaning.recommendation as Recommendation]
            )}
          >
            {t(
              `scorecards.recommendations.${leaning.recommendation as Recommendation}`
            )}
          </span>
        </li>
      ))}
    </ul>
  )
}

/** Where a score falls from 1 to 4, as a share of the track. */
function at(score: number) {
  return ((score - 1) / 3) * 100
}

/**
 * A competency for one finalist: the panel's average, the spread from the
 * lowest to the highest score on a 1–4 track, and every score with its reason.
 */
function CompetencyCell({ summary }: { summary?: CompetencySummary }) {
  const { t, i18n } = useTranslation()
  if (!summary || summary.average === null) {
    return (
      <p className="text-sm text-faint-foreground">
        {t("terna.scorecards.unscored")}
      </p>
    )
  }
  const average = summary.average
  const low = summary.low ?? average
  const high = summary.high ?? average
  const number = new Intl.NumberFormat(i18n.language, {
    minimumFractionDigits: 1,
    maximumFractionDigits: 1,
  })
  const described = t("terna.scorecards.range", {
    average: number.format(average),
    low,
    high,
    count: summary.n,
  })
  return (
    <div className="flex flex-col gap-2">
      <div className="flex items-center gap-3">
        <span className="font-mono text-lg leading-none font-medium tabular-nums">
          {number.format(average)}
        </span>
        <span
          role="img"
          aria-label={described}
          title={described}
          className="relative mx-1.5 h-4 flex-1"
        >
          {/* The 1–4 scale: a faint baseline with a tick at each score. */}
          <span
            aria-hidden="true"
            className="absolute inset-x-0 top-1/2 h-px -translate-y-1/2 bg-foreground/10"
          />
          {[1, 2, 3, 4].map((tick) => (
            <span
              key={tick}
              aria-hidden="true"
              style={{ left: `${at(tick)}%` }}
              className="absolute top-1/2 h-1.5 w-px -translate-x-1/2 -translate-y-1/2 bg-foreground/25"
            />
          ))}
          <span
            aria-hidden="true"
            style={{ left: `${at(low)}%`, width: `${at(high) - at(low)}%` }}
            className="absolute top-1/2 h-0.5 -translate-y-1/2 rounded-full bg-foreground/45"
          />
          <span
            aria-hidden="true"
            style={{ left: `${at(average)}%` }}
            className="absolute top-1/2 size-2.5 -translate-x-1/2 -translate-y-1/2 rounded-full bg-foreground ring-2 ring-background"
          />
        </span>
      </div>
      <p className="font-mono text-xs text-faint-foreground tabular-nums">
        {t("terna.scorecards.spread", { low, high, count: summary.n })}
      </p>
      <ul className="flex flex-col gap-1.5">
        {summary.ratings.map((rating) => (
          <li
            key={rating.interviewer_name}
            className="flex flex-col gap-0.5 border-l-2 border-border pl-2.5"
          >
            <span className="flex items-center gap-2 text-xs text-muted-foreground">
              <ScoreSteps score={rating.score} />
              {rating.interviewer_name}
            </span>
            <span className="line-clamp-3 text-xs/relaxed text-pretty print:line-clamp-none">
              {rating.justification}
            </span>
          </li>
        ))}
      </ul>
    </div>
  )
}

function Clips({
  finalist,
  edits,
}: {
  finalist: Finalist
  edits?: TernaEdits
}) {
  const { t } = useTranslation()
  const chosen = new Set(finalist.clips.map((clip) => clip.id))
  return (
    <div className="flex flex-col gap-3">
      {finalist.clips.length ? (
        <ul className="flex flex-col gap-3">
          {finalist.clips.map((clip) => (
            <ClipItem key={clip.id} clip={clip} />
          ))}
        </ul>
      ) : (
        <p className="text-sm text-faint-foreground">{t("terna.clips.none")}</p>
      )}
      {edits ? (
        <DropdownMenu>
          <DropdownMenuTrigger
            render={
              <Button
                variant="ghost"
                size="xs"
                className="-ml-2 w-fit text-muted-foreground"
                disabled={edits.busy}
                data-print="hide"
              >
                <ScissorsIcon data-icon="inline-start" aria-hidden="true" />
                {t("terna.clips.choose")}
              </Button>
            }
          />
          <DropdownMenuContent align="start" className="max-w-80 min-w-64">
            <DropdownMenuGroup>
              <DropdownMenuLabel>
                {t("terna.clips.chooseLabel", { max: MAX_CLIPS })}
              </DropdownMenuLabel>
              {finalist.clip_options.length === 0 ? (
                <p className="px-2 py-1.5 text-sm text-pretty text-muted-foreground">
                  {t("terna.clips.noOptions")}
                </p>
              ) : (
                finalist.clip_options.map((clip) => (
                  <DropdownMenuCheckboxItem
                    key={clip.id}
                    checked={chosen.has(clip.id)}
                    closeOnClick={false}
                    disabled={
                      clip.expired ||
                      (!chosen.has(clip.id) && chosen.size >= MAX_CLIPS)
                    }
                    onCheckedChange={(checked) => {
                      const next = finalist.clips
                        .map((c) => c.id)
                        .filter((id) => id !== clip.id)
                      edits.clips(
                        finalist.application,
                        checked ? [...next, clip.id] : next
                      )
                    }}
                  >
                    <span className="flex min-w-0 flex-col">
                      <span className="truncate">{clip.question}</span>
                      <span className="font-mono text-xs text-faint-foreground tabular-nums">
                        {t("clipPage.stretch", {
                          from: clockTime(clip.start),
                          to: clockTime(clip.end),
                        })}
                        {clip.expired ? ` · ${t("terna.clips.expired")}` : ""}
                      </span>
                    </span>
                  </DropdownMenuCheckboxItem>
                ))
              )}
            </DropdownMenuGroup>
          </DropdownMenuContent>
        </DropdownMenu>
      ) : null}
    </div>
  )
}

function ClipItem({ clip }: { clip: ClipSummary }) {
  const { t } = useTranslation()
  return (
    <li className="flex flex-col gap-1">
      <span className="flex items-baseline justify-between gap-3">
        <span className="line-clamp-2 min-w-0 text-xs font-medium text-pretty">
          {clip.question}
        </span>
        <span className="shrink-0 font-mono text-xs text-faint-foreground tabular-nums">
          {t("clipPage.stretch", {
            from: clockTime(clip.start),
            to: clockTime(clip.end),
          })}
        </span>
      </span>
      {clip.excerpt ? (
        <q className="line-clamp-3 border-l-2 border-primary-edge/70 pl-2.5 text-xs/relaxed text-pretty text-muted-foreground print:line-clamp-none">
          {clip.excerpt}
        </q>
      ) : null}
      {clip.path ? (
        <Link
          to={clip.path}
          className="-my-1 inline-flex w-fit items-center gap-1 rounded-sm py-1 text-xs font-medium underline-offset-4 hover:underline focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
          data-print="hide"
        >
          <FilmIcon aria-hidden="true" className="size-3.5" />
          {t("terna.clips.open")}
        </Link>
      ) : (
        <span className="text-xs text-faint-foreground">
          {t("terna.clips.expired")}
        </span>
      )}
    </li>
  )
}

function Note({ finalist, edits }: { finalist: Finalist; edits?: TernaEdits }) {
  const { t } = useTranslation()
  const id = useId()
  const [draft, setDraft] = useState(finalist.note)
  if (!edits) {
    return finalist.note ? (
      <p className="text-sm whitespace-pre-line">{finalist.note}</p>
    ) : (
      <p className="text-sm text-faint-foreground">{t("terna.note.none")}</p>
    )
  }
  return (
    <>
      <label htmlFor={id} className="sr-only">
        {t("terna.note.edit", { name: finalist.candidate })}
      </label>
      <Textarea
        id={id}
        value={draft}
        maxLength={2000}
        rows={3}
        placeholder={t("terna.note.placeholder")}
        onChange={(event) => setDraft(event.target.value)}
        onBlur={() => {
          if (draft.trim() !== finalist.note) {
            edits.note(finalist.application, draft.trim())
          }
        }}
        className="min-h-20 text-sm print:hidden"
      />
      <p className="hidden text-sm whitespace-pre-line print:block">
        {finalist.note}
      </p>
    </>
  )
}
