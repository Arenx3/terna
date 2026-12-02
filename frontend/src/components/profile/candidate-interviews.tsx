import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import {
  CalendarClockIcon,
  CalendarPlusIcon,
  CircleAlertIcon,
  ClipboardPenLineIcon,
} from "lucide-react"
import { useId, useState, type FormEvent } from "react"
import { useTranslation } from "react-i18next"

import { errorMessage } from "@/api/errors"
import {
  applicationInterviewsQuery,
  cancelInterview,
  createInterview,
  DURATIONS,
  fullWhen,
  INTERVIEW_MODES,
  interviewSlotsQuery,
  type Interview,
  type InterviewMode,
} from "@/api/interviews"
import type { Profile } from "@/api/profile"
import {
  panelScorecardsQuery,
  type PanelScorecards as PanelData,
} from "@/api/scorecards"
import { membersQuery } from "@/api/team"
import { useSession } from "@/auth/session"
import { ChoiceSelect } from "@/components/choice-select"
import { PanelScorecards } from "@/components/scorecards/panel-scorecards"
import { ScorecardDialog } from "@/components/scorecards/scorecard-form"
import {
  AlertDialog,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Skeleton } from "@/components/ui/skeleton"
import { cn } from "@/lib/utils"

/** This candidate's interviews: asked, set or called off, and a way to ask for one. */
export function CandidateInterviews({ profile }: { profile: Profile }) {
  const { t } = useTranslation()
  const { session } = useSession()
  const companyId = session?.company.id ?? ""
  const interviews = useQuery(applicationInterviewsQuery(companyId, profile.id))
  const panel = useQuery(panelScorecardsQuery(companyId, profile.id))
  const [asking, setAsking] = useState(false)

  return (
    <div className="flex flex-col gap-4">
      {profile.can_manage ? (
        <Button
          variant="outline"
          size="sm"
          className="self-start"
          onClick={() => setAsking(true)}
        >
          <CalendarPlusIcon data-icon="inline-start" aria-hidden="true" />
          {t("interviews.ask")}
        </Button>
      ) : null}
      {interviews.isPending ? (
        <Skeleton className="h-24 w-full" />
      ) : (interviews.data ?? []).length === 0 ? (
        <p className="text-sm text-muted-foreground">{t("interviews.none")}</p>
      ) : (
        <ul className="flex flex-col gap-2">
          {interviews.data?.map((interview) => (
            <InterviewRow
              key={interview.id}
              interview={interview}
              profile={profile}
              panel={panel.data}
            />
          ))}
        </ul>
      )}
      {panel.data ? <PanelScorecards data={panel.data} /> : null}
      {asking ? (
        <AskDialog profile={profile} onClose={() => setAsking(false)} />
      ) : null}
    </div>
  )
}

const STATUS_DOT: Record<Interview["status"], string> = {
  awaiting: "border border-dashed border-faint-foreground",
  scheduled: "bg-success",
  cancelled: "bg-faint-foreground/60",
}

function InterviewRow({
  interview,
  profile,
  panel,
}: {
  interview: Interview
  profile: Profile
  panel?: PanelData
}) {
  const { t, i18n } = useTranslation()
  const { session } = useSession()
  const companyId = session?.company.id ?? ""
  const queryClient = useQueryClient()
  const [confirming, setConfirming] = useState(false)
  const awaiting = interview.status === "awaiting"
  const slots = useQuery({
    ...interviewSlotsQuery(companyId, interview.id),
    enabled: awaiting,
  })
  const cancel = useMutation({
    mutationFn: () => cancelInterview(interview.id),
    onSuccess: () => {
      setConfirming(false)
      void queryClient.invalidateQueries({
        queryKey: applicationInterviewsQuery(companyId, profile.id).queryKey,
      })
    },
  })
  const cancelled = interview.status === "cancelled"
  const [scoring, setScoring] = useState(false)
  // When the row first showed: an interview that starts meanwhile shows on refresh.
  const [now] = useState(() => Date.now())
  const held =
    interview.status === "scheduled" &&
    interview.starts_at !== null &&
    new Date(interview.starts_at).getTime() <= now
  const onPanel = interview.panel.some(
    (person) => person.id === session?.user.id
  )
  const mine = panel?.scorecards.find(
    (card) => card.mine && card.interview.id === interview.id
  )
  const progress = panel?.progress.find(
    (row) => row.interview.id === interview.id
  )
  const list = new Intl.ListFormat(i18n.language)

  return (
    <li className="flex flex-col gap-2 rounded-lg border bg-card px-4 py-3">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <span
          className={cn(
            "min-w-0 flex-1 truncate text-sm font-medium",
            cancelled && "text-muted-foreground line-through"
          )}
        >
          {interview.title}
        </span>
        <span className="inline-flex items-center gap-1.5 text-xs text-muted-foreground">
          <span
            aria-hidden="true"
            className={cn("size-2 rounded-full", STATUS_DOT[interview.status])}
          />
          {t(`interviews.status.${interview.status}`)}
        </span>
      </div>
      {interview.starts_at && !cancelled ? (
        <p className="flex items-center gap-2 text-sm">
          <CalendarClockIcon
            aria-hidden="true"
            className="size-4 shrink-0 text-muted-foreground"
          />
          {fullWhen(interview.starts_at, i18n.language)}
        </p>
      ) : null}
      <p className="text-xs text-pretty text-faint-foreground">
        {[
          t("interviews.minutes", { count: interview.duration_minutes }),
          t(`interviews.modes.${interview.mode}`),
          new Intl.ListFormat(i18n.language).format(
            interview.panel.map((person) => person.full_name)
          ),
        ].join(" · ")}
      </p>
      {awaiting && slots.data ? (
        slots.data.without_hours.length > 0 ? (
          <p className="flex items-start gap-2 text-xs text-pretty text-destructive">
            <CircleAlertIcon
              aria-hidden="true"
              className="mt-px size-3.5 shrink-0"
            />
            {t("interviews.withoutHours", {
              names: slots.data.without_hours.join(", "),
            })}
          </p>
        ) : (
          <p className="text-xs text-muted-foreground">
            {t("interviews.slotsOpen", { count: slots.data.starts.length })}
          </p>
        )
      ) : null}
      {held && progress ? (
        <p className="text-xs text-pretty text-muted-foreground">
          {progress.waiting.length === 0
            ? t("scorecards.allSent")
            : t("scorecards.progress", {
                sent: progress.sent.length,
                total: progress.sent.length + progress.waiting.length,
                waiting: list.format(progress.waiting),
              })}
        </p>
      ) : null}
      {held && onPanel ? (
        <Button
          size="sm"
          variant={mine?.status === "submitted" ? "outline" : "default"}
          className="self-start"
          onClick={() => setScoring(true)}
        >
          <ClipboardPenLineIcon data-icon="inline-start" aria-hidden="true" />
          {mine?.status === "submitted"
            ? t("scorecards.viewMine")
            : t("scorecards.fillMine")}
        </Button>
      ) : null}
      {scoring ? (
        <ScorecardDialog
          interviewId={interview.id}
          title={interview.title}
          onClose={() => setScoring(false)}
          onSent={() =>
            void queryClient.invalidateQueries({
              queryKey: panelScorecardsQuery(companyId, profile.id).queryKey,
            })
          }
        />
      ) : null}
      {profile.can_manage && !cancelled ? (
        <Button
          variant="ghost"
          size="sm"
          className="-ml-2.5 self-start text-muted-foreground hover:text-destructive"
          onClick={() => setConfirming(true)}
        >
          {t("interviews.cancel")}
        </Button>
      ) : null}
      <AlertDialog open={confirming} onOpenChange={setConfirming}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>
              {t("interviews.cancelTitle", { title: interview.title })}
            </AlertDialogTitle>
            <AlertDialogDescription>
              {interview.status === "scheduled"
                ? t("interviews.cancelScheduled")
                : t("interviews.cancelAwaiting")}
            </AlertDialogDescription>
          </AlertDialogHeader>
          {cancel.isError ? (
            <p role="alert" className="text-sm text-destructive">
              {errorMessage(t, cancel.error)}
            </p>
          ) : null}
          <AlertDialogFooter>
            <AlertDialogCancel>{t("interviews.keep")}</AlertDialogCancel>
            <Button
              variant="destructive"
              disabled={cancel.isPending}
              onClick={() => cancel.mutate()}
            >
              {t("interviews.cancelConfirm")}
            </Button>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </li>
  )
}

function dateInput(daysAhead: number) {
  const date = new Date()
  date.setDate(date.getDate() + daysAhead)
  const pad = (value: number) => String(value).padStart(2, "0")
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`
}

function AskDialog({
  profile,
  onClose,
}: {
  profile: Profile
  onClose: () => void
}) {
  const { t } = useTranslation()
  const { session } = useSession()
  const companyId = session?.company.id ?? ""
  const queryClient = useQueryClient()
  const members = useQuery(membersQuery(companyId))
  const ids = {
    title: useId(),
    duration: useId(),
    mode: useId(),
    location: useId(),
    panel: useId(),
    from: useId(),
    to: useId(),
  }
  const [title, setTitle] = useState(t("interviews.defaultTitle"))
  const [duration, setDuration] = useState("60")
  const [mode, setMode] = useState<InterviewMode>("video")
  const [location, setLocation] = useState("")
  const [panel, setPanel] = useState<string[]>(
    session?.user.id ? [session.user.id] : []
  )
  const [from, setFrom] = useState(dateInput(1))
  const [to, setTo] = useState(dateInput(8))
  const ask = useMutation({
    mutationFn: () =>
      createInterview(profile.id, {
        title: title.trim(),
        duration_minutes: Number(duration),
        mode,
        location: location.trim(),
        panel,
        // Whole days where the recruiter is: from the first morning to the last night.
        window_starts_at: new Date(`${from}T00:00`).toISOString(),
        window_ends_at: new Date(`${to}T23:59`).toISOString(),
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: applicationInterviewsQuery(companyId, profile.id).queryKey,
      })
      onClose()
    },
  })

  function submit(event: FormEvent) {
    event.preventDefault()
    ask.mutate()
  }

  return (
    <Dialog open onOpenChange={(open) => (open ? null : onClose())}>
      <DialogContent className="max-h-[calc(100svh-2rem)] overflow-y-auto sm:max-w-lg">
        <form onSubmit={submit} className="flex flex-col gap-5">
          <DialogHeader>
            <DialogTitle>
              {t("interviews.askTitle", { name: profile.candidate.full_name })}
            </DialogTitle>
            <DialogDescription>
              {t("interviews.askDescription")}
            </DialogDescription>
          </DialogHeader>
          <div className="flex flex-col gap-1.5">
            <label htmlFor={ids.title} className="text-sm font-medium">
              {t("interviews.title")}
            </label>
            <Input
              id={ids.title}
              value={title}
              maxLength={120}
              required
              autoComplete="off"
              onChange={(event) => setTitle(event.target.value)}
            />
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="flex flex-col gap-1.5">
              <label htmlFor={ids.duration} className="text-sm font-medium">
                {t("interviews.duration")}
              </label>
              <ChoiceSelect
                id={ids.duration}
                value={duration}
                onChange={setDuration}
                choices={DURATIONS.map((minutes) => ({
                  value: String(minutes),
                  label: t("interviews.minutes", { count: minutes }),
                }))}
              />
            </div>
            <div className="flex flex-col gap-1.5">
              <label htmlFor={ids.mode} className="text-sm font-medium">
                {t("interviews.mode")}
              </label>
              <ChoiceSelect
                id={ids.mode}
                value={mode}
                onChange={setMode}
                choices={INTERVIEW_MODES.map((value) => ({
                  value,
                  label: t(`interviews.modes.${value}`),
                }))}
              />
            </div>
          </div>
          <div className="flex flex-col gap-1.5">
            <label htmlFor={ids.location} className="text-sm font-medium">
              {t(`interviews.where.${mode}`)}
            </label>
            <Input
              id={ids.location}
              value={location}
              maxLength={500}
              autoComplete="off"
              type={
                mode === "video" ? "url" : mode === "phone" ? "tel" : "text"
              }
              onChange={(event) => setLocation(event.target.value)}
              placeholder={t(`interviews.wherePlaceholder.${mode}`)}
            />
          </div>
          <fieldset className="flex flex-col gap-2">
            <legend className="mb-1 text-sm font-medium">
              {t("interviews.panel")}
            </legend>
            {members.isPending ? (
              <Skeleton className="h-20 w-full" />
            ) : (
              <div className="flex max-h-48 flex-col gap-1 overflow-y-auto rounded-lg border p-2">
                {members.data?.map((member) => {
                  const checked = panel.includes(member.user.id)
                  return (
                    <label
                      key={member.id}
                      className="flex cursor-pointer items-center gap-2 rounded-md px-2 py-1.5 text-sm hover:bg-foreground/[0.04]"
                    >
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() =>
                          setPanel((current) =>
                            checked
                              ? current.filter((id) => id !== member.user.id)
                              : [...current, member.user.id]
                          )
                        }
                        className="size-4 accent-foreground"
                      />
                      <span className="flex-1">{member.user.full_name}</span>
                      <span className="text-xs text-faint-foreground">
                        {t(`roles.${member.role}`)}
                      </span>
                    </label>
                  )
                })}
              </div>
            )}
          </fieldset>
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="flex flex-col gap-1.5">
              <label htmlFor={ids.from} className="text-sm font-medium">
                {t("interviews.from")}
              </label>
              <Input
                id={ids.from}
                type="date"
                required
                value={from}
                min={dateInput(0)}
                onChange={(event) => setFrom(event.target.value)}
              />
            </div>
            <div className="flex flex-col gap-1.5">
              <label htmlFor={ids.to} className="text-sm font-medium">
                {t("interviews.to")}
              </label>
              <Input
                id={ids.to}
                type="date"
                required
                value={to}
                min={from}
                onChange={(event) => setTo(event.target.value)}
              />
            </div>
          </div>
          {ask.isError ? (
            <p role="alert" className="text-sm text-destructive">
              {errorMessage(t, ask.error)}
            </p>
          ) : null}
          <DialogFooter>
            <Button type="button" variant="ghost" onClick={onClose}>
              {t("board.reject.cancel")}
            </Button>
            <Button
              type="submit"
              disabled={ask.isPending || panel.length === 0 || !title.trim()}
            >
              {ask.isPending ? t("interviews.asking") : t("interviews.send")}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
