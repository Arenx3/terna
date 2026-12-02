import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import {
  CalendarCheckIcon,
  CalendarClockIcon,
  CalendarPlusIcon,
} from "lucide-react"
import { useId, useState } from "react"
import { useTranslation } from "react-i18next"

import { errorMessage } from "@/api/errors"
import {
  bookInterview,
  byDay,
  calendarUrl,
  clock,
  fullWhen,
  portalSlotsQuery,
} from "@/api/interviews"
import { portalQuery, type PortalApplication } from "@/api/portal"
import { Button, buttonVariants } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import { fillSlots } from "@/lib/slots"
import { cn } from "@/lib/utils"

type PortalInterviewData = PortalApplication["interviews"][number]

// A week of days is plenty to choose from at a glance; the rest are a click away.
const DAYS_SHOWN = 5

/**
 * An interview in the candidate's portal: pick a time among those the whole
 * panel has free, then the time itself, a file for their calendar, and a way
 * to change it.
 */
export function PortalInterview({
  token,
  interview,
}: {
  token: string
  interview: PortalInterviewData
}) {
  const { t, i18n } = useTranslation()
  const [changing, setChanging] = useState(false)
  const titleId = useId()
  const scheduled = interview.status === "scheduled" && interview.starts_at

  return (
    <section
      aria-labelledby={titleId}
      className="flex flex-col gap-4 rounded-lg border p-5"
    >
      <div className="flex items-start gap-3">
        {scheduled ? (
          <CalendarCheckIcon
            aria-hidden="true"
            className="mt-0.5 size-4 shrink-0 text-success"
          />
        ) : (
          <CalendarClockIcon
            aria-hidden="true"
            className="mt-0.5 size-4 shrink-0 text-muted-foreground"
          />
        )}
        <div className="flex flex-col gap-1">
          <h3 id={titleId} className="text-sm font-medium">
            {scheduled
              ? t("portal.interview.scheduled", { title: interview.title })
              : t("portal.interview.pick", { title: interview.title })}
          </h3>
          <p className="text-xs text-pretty text-muted-foreground">
            {[
              t("interviews.minutes", { count: interview.duration_minutes }),
              t(`interviews.modes.${interview.mode}`),
            ].join(" · ")}
          </p>
        </div>
      </div>

      {scheduled && !changing ? (
        <div className="flex flex-col gap-3 sm:pl-7">
          <p className="text-base font-medium first-letter:uppercase">
            {fullWhen(interview.starts_at as string, i18n.language)}
          </p>
          {interview.location ? <Where interview={interview} /> : null}
          <div className="flex flex-wrap gap-2">
            <a
              href={calendarUrl(token, interview.id)}
              download="interview.ics"
              className={buttonVariants({ variant: "outline", size: "sm" })}
            >
              <CalendarPlusIcon data-icon="inline-start" aria-hidden="true" />
              {t("portal.interview.addToCalendar")}
            </a>
            <Button variant="ghost" size="sm" onClick={() => setChanging(true)}>
              {t("portal.interview.change")}
            </Button>
          </div>
        </div>
      ) : (
        <SlotPicker
          token={token}
          interview={interview}
          onBooked={() => setChanging(false)}
          onCancel={scheduled ? () => setChanging(false) : undefined}
        />
      )}
    </section>
  )
}

function Where({ interview }: { interview: PortalInterviewData }) {
  const { t } = useTranslation()
  const link =
    interview.mode === "video" && /^https?:\/\//.test(interview.location)
  return (
    <p className="text-sm text-pretty break-words text-muted-foreground">
      {fillSlots(t("portal.interview.where"), {
        mode: t(`interviews.modes.${interview.mode}`),
        place: link ? (
          <a
            href={interview.location}
            target="_blank"
            rel="noreferrer"
            className="rounded-sm text-foreground underline underline-offset-4 focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
          >
            {interview.location}
          </a>
        ) : (
          <span className="text-foreground">{interview.location}</span>
        ),
      })}
    </p>
  )
}

function SlotPicker({
  token,
  interview,
  onBooked,
  onCancel,
}: {
  token: string
  interview: PortalInterviewData
  onBooked: () => void
  onCancel?: () => void
}) {
  const { t, i18n } = useTranslation()
  const queryClient = useQueryClient()
  const slots = useQuery(portalSlotsQuery(token, interview.id))
  const [chosen, setChosen] = useState<string | null>(null)
  const [allDays, setAllDays] = useState(false)
  const book = useMutation({
    mutationFn: (startsAt: string) =>
      bookInterview(token, interview.id, startsAt),
    onSuccess: (next) => {
      queryClient.setQueryData(portalQuery(token).queryKey, next)
      onBooked()
    },
    // Someone else took it: show what's left.
    onError: () => void slots.refetch(),
  })
  const zone = Intl.DateTimeFormat().resolvedOptions().timeZone

  if (slots.isPending) {
    return <Skeleton className="h-28 sm:ml-7" />
  }
  const days = byDay(slots.data?.starts ?? [], i18n.language)
  if (days.length === 0) {
    return (
      <p className="text-sm text-pretty text-muted-foreground sm:pl-7">
        {t("portal.interview.noTimes")}
      </p>
    )
  }
  const shown = allDays ? days : days.slice(0, DAYS_SHOWN)

  return (
    <div className="flex flex-col gap-4 sm:pl-7">
      <p className="text-xs text-faint-foreground">
        {t("portal.interview.inYourZone", { zone })}
      </p>
      <div className="flex flex-col gap-3">
        {shown.map(([day, starts]) => (
          <div
            key={day}
            role="group"
            aria-label={day}
            className="flex flex-col gap-1.5"
          >
            <span className="text-xs font-medium text-muted-foreground first-letter:uppercase">
              {day}
            </span>
            <div className="flex flex-wrap gap-1.5">
              {starts.map((start) => (
                <button
                  key={start}
                  type="button"
                  aria-pressed={chosen === start}
                  onClick={() => setChosen(start)}
                  className={cn(
                    "h-8 min-w-16 rounded-md border px-2.5 text-sm tabular-nums transition-colors hover:border-foreground/40 focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none",
                    chosen === start &&
                      "border-foreground bg-foreground text-background hover:border-foreground"
                  )}
                >
                  {clock(start, i18n.language)}
                </button>
              ))}
            </div>
          </div>
        ))}
      </div>
      {days.length > DAYS_SHOWN ? (
        <Button
          variant="ghost"
          size="sm"
          className="-ml-2.5 self-start"
          aria-expanded={allDays}
          onClick={() => setAllDays((value) => !value)}
        >
          {allDays
            ? t("portal.interview.fewerDays")
            : t("portal.interview.moreDays", {
                count: days.length - DAYS_SHOWN,
              })}
        </Button>
      ) : null}
      <div className="flex flex-wrap items-center gap-2">
        <Button
          disabled={!chosen || book.isPending}
          onClick={() => chosen && book.mutate(chosen)}
        >
          {book.isPending
            ? t("portal.interview.booking")
            : chosen
              ? t("portal.interview.confirm", {
                  when: fullWhen(chosen, i18n.language),
                })
              : t("portal.interview.chooseFirst")}
        </Button>
        {onCancel ? (
          <Button variant="ghost" onClick={onCancel}>
            {t("portal.interview.keepTime")}
          </Button>
        ) : null}
      </div>
      {book.isError ? (
        <p role="alert" className="text-sm text-destructive">
          {errorMessage(t, book.error)}
        </p>
      ) : null}
    </div>
  )
}
