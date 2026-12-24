import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import {
  CheckIcon,
  CopyIcon,
  MinusIcon,
  PlusIcon,
  Trash2Icon,
  XIcon,
} from "lucide-react"
import { useId, useState, type FormEvent } from "react"
import { useTranslation } from "react-i18next"

import { errorMessage } from "@/api/errors"
import {
  addTimeOff,
  removeTimeOff,
  saveSchedule,
  scheduleQuery,
  timeOffQuery,
  type Schedule,
  type WeeklyBlock,
} from "@/api/interviews"
import { useSession } from "@/auth/session"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Skeleton } from "@/components/ui/skeleton"
import { useDocumentTitle } from "@/hooks/use-document-title"

// Monday first, as the week is lived at work.
const DAYS = [0, 1, 2, 3, 4, 5, 6]
const ZONES =
  typeof Intl.supportedValuesOf === "function"
    ? Intl.supportedValuesOf("timeZone")
    : []

function dayName(weekday: number, language: string) {
  // 2024-01-01 was a Monday.
  return new Intl.DateTimeFormat(language, { weekday: "long" }).format(
    new Date(2024, 0, 1 + weekday)
  )
}

/**
 * When someone on the team can interview. Candidates pick among the times the
 * whole panel is free, so this is what makes self-scheduling work.
 */
export function AvailabilityPage() {
  const { t } = useTranslation()
  const { session } = useSession()
  const companyId = session?.company.id ?? ""
  const schedule = useQuery(scheduleQuery(companyId))
  useDocumentTitle(t("availability.title"))

  return (
    <div className="flex max-w-3xl flex-col gap-10">
      <header className="flex flex-col gap-2">
        <h1 className="text-3xl">{t("availability.title")}</h1>
        <p className="text-pretty text-muted-foreground">
          {t("availability.description")}
        </p>
      </header>
      {schedule.isPending ? (
        <Skeleton className="h-96 w-full" />
      ) : schedule.isError ? (
        <p role="alert" className="text-sm text-destructive">
          {errorMessage(t, schedule.error)}
        </p>
      ) : (
        <WeeklyHours
          key={companyId}
          companyId={companyId}
          initial={schedule.data}
        />
      )}
      <TimeOffList companyId={companyId} />
    </div>
  )
}

function WeeklyHours({
  companyId,
  initial,
}: {
  companyId: string
  initial: Schedule
}) {
  const { t, i18n } = useTranslation()
  const queryClient = useQueryClient()
  const ids = { zone: useId(), zones: useId(), title: useId() }
  const browserZone = Intl.DateTimeFormat().resolvedOptions().timeZone
  const [zone, setZone] = useState(
    initial.weekly.length === 0 ? browserZone : initial.timezone
  )
  const [blocks, setBlocks] = useState<WeeklyBlock[]>(initial.weekly)
  const save = useMutation({
    mutationFn: () => saveSchedule({ timezone: zone, weekly: blocks }),
    onSuccess: (saved) =>
      queryClient.setQueryData(scheduleQuery(companyId).queryKey, saved),
  })
  const dirty =
    zone !== initial.timezone ||
    JSON.stringify(blocks) !== JSON.stringify(initial.weekly)

  const update = (index: number, patch: Partial<WeeklyBlock>) =>
    setBlocks((current) =>
      current.map((block, i) => (i === index ? { ...block, ...patch } : block))
    )
  const copyMonday = () =>
    setBlocks((current) => {
      const monday = current.filter((block) => block.weekday === 0)
      const rest = current.filter((block) => block.weekday > 4)
      const weekdays = [0, 1, 2, 3, 4].flatMap((weekday) =>
        monday.map((block) => ({ ...block, weekday }))
      )
      return [...weekdays, ...rest]
    })

  return (
    <section aria-labelledby={ids.title} className="flex flex-col gap-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <h2 id={ids.title} className="text-base font-semibold">
          {t("availability.weekly")}
        </h2>
        <div className="flex flex-col gap-1.5">
          <label htmlFor={ids.zone} className="text-xs text-muted-foreground">
            {t("availability.timezone")}
          </label>
          <Input
            id={ids.zone}
            list={ids.zones}
            value={zone}
            onChange={(event) => setZone(event.target.value)}
            autoComplete="off"
            spellCheck={false}
            className="w-64"
          />
          <datalist id={ids.zones}>
            {ZONES.map((name) => (
              <option key={name} value={name} />
            ))}
          </datalist>
        </div>
      </div>

      <ol className="@container flex flex-col divide-y rounded-xl border">
        {DAYS.map((weekday) => {
          const day = blocks
            .map((block, index) => ({ block, index }))
            .filter(({ block }) => block.weekday === weekday)
          const name = dayName(weekday, i18n.language)
          return (
            <li
              key={weekday}
              className="grid gap-3 px-4 py-3 @lg:grid-cols-[8rem_1fr] @lg:items-start"
            >
              <span className="pt-1.5 text-sm font-medium first-letter:uppercase">
                {name}
              </span>
              <div className="flex flex-col gap-2">
                {day.length === 0 ? (
                  <span className="pt-1.5 text-sm text-faint-foreground">
                    {t("availability.unavailable")}
                  </span>
                ) : (
                  day.map(({ block, index }) => (
                    <div key={index} className="flex items-center gap-2">
                      <Input
                        type="time"
                        step={1800}
                        value={block.start}
                        aria-label={t("availability.from", { day: name })}
                        onChange={(event) =>
                          update(index, { start: event.target.value })
                        }
                        className="min-w-0 flex-1 tabular-nums md:h-8 @lg:w-34 @lg:flex-none"
                      />
                      <MinusIcon
                        aria-hidden="true"
                        className="size-3 shrink-0 text-faint-foreground"
                      />
                      <Input
                        type="time"
                        step={1800}
                        value={block.end}
                        aria-label={t("availability.to", { day: name })}
                        onChange={(event) =>
                          update(index, { end: event.target.value })
                        }
                        className="min-w-0 flex-1 tabular-nums md:h-8 @lg:w-34 @lg:flex-none"
                      />
                      <Button
                        variant="ghost"
                        size="icon-sm"
                        aria-label={t("availability.removeBlock", {
                          day: name,
                        })}
                        onClick={() =>
                          setBlocks((current) =>
                            current.filter((_, i) => i !== index)
                          )
                        }
                      >
                        <XIcon aria-hidden="true" />
                      </Button>
                    </div>
                  ))
                )}
              </div>
              <div className="-ms-1.5 flex flex-wrap gap-1 @lg:col-start-2">
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() =>
                    setBlocks((current) => [
                      ...current,
                      { weekday, start: "09:00", end: "13:00" },
                    ])
                  }
                >
                  <PlusIcon data-icon="inline-start" aria-hidden="true" />
                  {t("availability.addBlock")}
                  <span className="sr-only"> {name}</span>
                </Button>
                {weekday === 0 && day.length > 0 ? (
                  <Button variant="ghost" size="sm" onClick={copyMonday}>
                    <CopyIcon data-icon="inline-start" aria-hidden="true" />
                    {t("availability.copyMonday")}
                  </Button>
                ) : null}
              </div>
            </li>
          )
        })}
      </ol>

      <div className="flex flex-wrap items-center gap-3">
        <Button
          disabled={!dirty || save.isPending}
          onClick={() => save.mutate()}
        >
          {save.isPending ? t("availability.saving") : t("availability.save")}
        </Button>
        {save.isSuccess && !dirty ? (
          <span
            role="status"
            className="flex items-center gap-1.5 text-sm text-muted-foreground"
          >
            <CheckIcon aria-hidden="true" className="size-4 text-success" />
            {t("availability.saved")}
          </span>
        ) : null}
        {save.isError ? (
          <p role="alert" className="text-sm text-destructive">
            {errorMessage(t, save.error)}
          </p>
        ) : null}
      </div>
    </section>
  )
}

function TimeOffList({ companyId }: { companyId: string }) {
  const { t, i18n } = useTranslation()
  const queryClient = useQueryClient()
  const rows = useQuery(timeOffQuery(companyId))
  const ids = { title: useId(), from: useId(), to: useId(), note: useId() }
  const [from, setFrom] = useState("")
  const [to, setTo] = useState("")
  const [note, setNote] = useState("")
  const refresh = () =>
    queryClient.invalidateQueries({
      queryKey: timeOffQuery(companyId).queryKey,
    })
  const add = useMutation({
    mutationFn: () =>
      addTimeOff({
        starts_at: new Date(from).toISOString(),
        ends_at: new Date(to).toISOString(),
        note,
      }),
    onSuccess: () => {
      setFrom("")
      setTo("")
      setNote("")
      void refresh()
    },
  })
  const remove = useMutation({
    mutationFn: (id: number) => removeTimeOff(id),
    onSuccess: refresh,
  })
  const range = new Intl.DateTimeFormat(i18n.language, {
    dateStyle: "medium",
    timeStyle: "short",
  })

  function submit(event: FormEvent) {
    event.preventDefault()
    if (from && to) add.mutate()
  }

  return (
    <section
      aria-labelledby={ids.title}
      className="@container flex flex-col gap-4"
    >
      <div className="flex flex-col gap-1">
        <h2 id={ids.title} className="text-base font-semibold">
          {t("availability.timeOff")}
        </h2>
        <p className="text-sm text-pretty text-muted-foreground">
          {t("availability.timeOffHint")}
        </p>
      </div>
      {(rows.data ?? []).length > 0 ? (
        <ul className="flex flex-col divide-y rounded-xl border">
          {rows.data?.map((row) => (
            <li key={row.id} className="flex items-center gap-3 px-4 py-2.5">
              <span className="flex-1 text-sm tabular-nums">
                {range.formatRange(
                  new Date(row.starts_at),
                  new Date(row.ends_at)
                )}
                {row.note ? (
                  <span className="text-muted-foreground"> · {row.note}</span>
                ) : null}
              </span>
              <Button
                variant="ghost"
                size="icon-sm"
                aria-label={t("availability.removeTimeOff")}
                disabled={remove.isPending}
                onClick={() => remove.mutate(row.id)}
              >
                <Trash2Icon aria-hidden="true" />
              </Button>
            </li>
          ))}
        </ul>
      ) : null}
      <form
        onSubmit={submit}
        className="grid gap-3 @lg:grid-cols-2 @lg:items-end @3xl:grid-cols-[auto_auto_1fr_auto]"
      >
        <div className="flex flex-col gap-1.5">
          <label htmlFor={ids.from} className="text-xs text-muted-foreground">
            {t("availability.offFrom")}
          </label>
          <Input
            id={ids.from}
            type="datetime-local"
            required
            value={from}
            onChange={(event) => setFrom(event.target.value)}
          />
        </div>
        <div className="flex flex-col gap-1.5">
          <label htmlFor={ids.to} className="text-xs text-muted-foreground">
            {t("availability.offTo")}
          </label>
          <Input
            id={ids.to}
            type="datetime-local"
            required
            min={from || undefined}
            value={to}
            onChange={(event) => setTo(event.target.value)}
          />
        </div>
        <div className="flex flex-col gap-1.5 @lg:col-span-2 @3xl:col-span-1">
          <label htmlFor={ids.note} className="text-xs text-muted-foreground">
            {t("availability.offNote")}
          </label>
          <Input
            id={ids.note}
            value={note}
            maxLength={200}
            autoComplete="off"
            onChange={(event) => setNote(event.target.value)}
            placeholder={t("availability.offNotePlaceholder")}
          />
        </div>
        <Button
          type="submit"
          variant="outline"
          disabled={add.isPending}
          className="@lg:justify-self-start @3xl:justify-self-auto"
        >
          {t("availability.addTimeOff")}
        </Button>
      </form>
      {add.isError ? (
        <p role="alert" className="text-sm text-destructive">
          {errorMessage(t, add.error)}
        </p>
      ) : null}
    </section>
  )
}
