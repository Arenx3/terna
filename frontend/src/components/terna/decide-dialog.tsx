import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import {
  ArrowLeftIcon,
  ArrowRightIcon,
  MailIcon,
  MailXIcon,
} from "lucide-react"
import { useId, useState } from "react"
import { useTranslation } from "react-i18next"

import { errorMessage } from "@/api/errors"
import {
  closingQuery,
  decideShortlist,
  type Closing,
  type ClosingDraft,
  type Shortlist,
} from "@/api/shortlists"
import { useSession } from "@/auth/session"
import { ChoiceSelect } from "@/components/choice-select"
import { PERSON_VARIABLES } from "@/components/emails/email-blocks"
import { FIELD, TokenField, UnknownData } from "@/components/emails/token-field"
import { useStageLabel } from "@/components/jobs/stages-editor"
import { scheduledFor, type When } from "@/components/profile/candidate-emails"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Skeleton } from "@/components/ui/skeleton"
import { Textarea } from "@/components/ui/textarea"
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group"
import type { StageKind } from "@/api/jobs"
import { cn } from "@/lib/utils"

type Choice = "send" | "skip"

/**
 * The hiring manager's decision, in two steps: who, and why; then how the
 * process closes for everyone else still in it. Each of them gets the closing
 * email, written from the company's template and sent when chosen, or is closed
 * without one: on purpose, person by person, never by omission.
 */
export function DecideDialog({
  data,
  open,
  onOpenChange,
  onDecided,
}: {
  data: Shortlist
  open: boolean
  onOpenChange: (open: boolean) => void
  onDecided: (next: Shortlist) => void
}) {
  const { t } = useTranslation()
  const { session } = useSession()
  const queryClient = useQueryClient()
  const companyId = session?.company.id ?? ""
  const jobId = data.job.id
  const ids = {
    reason: useId(),
    when: useId(),
    chosen: useId(),
    whoError: useId(),
    reasonError: useId(),
  }
  // What step 1 still needs, said next to it once someone tries to go on.
  const [missing, setMissing] = useState<"chosen" | "reason" | null>(null)
  const [step, setStep] = useState<1 | 2>(1)
  const [chosen, setChosen] = useState<number | null>(null)
  const [reason, setReason] = useState("")
  const [choices, setChoices] = useState<Record<number, Choice>>({})
  // The company's wording until someone edits it, per language.
  const [edited, setEdited] = useState<Record<string, ClosingDraft>>({})
  const [when, setWhen] = useState<When>("tomorrow")
  const closing = useQuery({ ...closingQuery(companyId, jobId), enabled: open })
  const drafts = (closing.data?.drafts ?? []).map(
    (draft) => edited[draft.language] ?? draft
  )

  const others = (closing.data?.people ?? []).filter(
    (person) => person.application !== chosen
  )
  const choiceOf = (application: number): Choice =>
    choices[application] ?? "send"
  const sending = others.filter((p) => choiceOf(p.application) === "send")
  const skipping = others.filter((p) => choiceOf(p.application) === "skip")
  const languages = new Set(sending.map((p) => p.language))

  const decide = useMutation({
    mutationFn: () =>
      decideShortlist(jobId, {
        chosen: chosen as number,
        reason: reason.trim(),
        send: sending.map((p) => p.application),
        skip: skipping.map((p) => p.application),
        drafts: drafts.filter((d) => languages.has(d.language)),
        scheduled_for: scheduledFor(when),
      }),
    onSuccess: (next) => {
      onDecided(next)
      void queryClient.invalidateQueries({ queryKey: ["jobs", companyId] })
      void queryClient.invalidateQueries({
        queryKey: ["applications", companyId],
      })
      onOpenChange(false)
    },
  })

  const reset = () => {
    setStep(1)
    setChosen(null)
    setReason("")
    setMissing(null)
    setChoices({})
    setEdited({})
    setWhen("tomorrow")
    decide.reset()
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!next) reset()
        onOpenChange(next)
      }}
    >
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto overscroll-contain sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>
            {step === 1
              ? t("terna.decide.title")
              : t("terna.decide.closeTitle")}
          </DialogTitle>
          <DialogDescription>
            {step === 1
              ? t("terna.decide.description")
              : t("terna.decide.closeDescription")}
          </DialogDescription>
        </DialogHeader>
        <p className="font-mono text-xs text-faint-foreground tabular-nums">
          {t("terna.decide.step", { step, total: 2 })}
        </p>

        {step === 1 ? (
          <form
            id={ids.chosen}
            className="flex flex-col gap-5"
            onSubmit={(event) => {
              event.preventDefault()
              const form = event.currentTarget
              if (chosen === null) {
                setMissing("chosen")
                form.querySelector<HTMLInputElement>("input:enabled")?.focus()
              } else if (!reason.trim()) {
                setMissing("reason")
                form.querySelector<HTMLTextAreaElement>("textarea")?.focus()
              } else {
                setMissing(null)
                setStep(2)
              }
            }}
          >
            <fieldset
              className="flex flex-col gap-2"
              aria-describedby={missing === "chosen" ? ids.whoError : undefined}
            >
              <legend className="mb-2 text-sm font-medium">
                {t("terna.decide.who")}
              </legend>
              {data.finalists.map((finalist) => (
                <label
                  key={finalist.application}
                  className={cn(
                    "flex cursor-pointer items-center gap-3 rounded-lg border px-3 py-2.5 transition-colors has-checked:border-primary-edge has-checked:bg-secondary has-focus-visible:ring-2 has-focus-visible:ring-ring",
                    !finalist.in_process && "cursor-not-allowed opacity-60"
                  )}
                >
                  <input
                    type="radio"
                    name="chosen"
                    value={finalist.application}
                    checked={chosen === finalist.application}
                    disabled={!finalist.in_process}
                    onChange={() => {
                      setChosen(finalist.application)
                      if (missing === "chosen") setMissing(null)
                    }}
                    className="size-4 accent-primary"
                  />
                  <span className="flex-1 text-sm font-medium">
                    {finalist.candidate}
                  </span>
                  {!finalist.in_process ? (
                    <span className="text-xs text-destructive">
                      {t("terna.outOfProcess")}
                    </span>
                  ) : null}
                </label>
              ))}
              {missing === "chosen" ? (
                <p
                  id={ids.whoError}
                  role="alert"
                  className="text-sm text-destructive"
                >
                  {t("terna.decide.pickOne")}
                </p>
              ) : null}
            </fieldset>
            <div className="flex flex-col gap-1.5">
              <label htmlFor={ids.reason} className="text-sm font-medium">
                {t("terna.decide.why")}
              </label>
              <Textarea
                id={ids.reason}
                name="reason"
                autoComplete="off"
                value={reason}
                onChange={(event) => {
                  setReason(event.target.value)
                  if (missing === "reason") setMissing(null)
                }}
                rows={4}
                maxLength={3000}
                aria-invalid={missing === "reason" || undefined}
                aria-describedby={
                  missing === "reason" ? ids.reasonError : undefined
                }
                placeholder={t("terna.decide.whyPlaceholder")}
              />
              {missing === "reason" ? (
                <p
                  id={ids.reasonError}
                  role="alert"
                  className="text-sm text-destructive"
                >
                  {t("terna.decide.reasonRequired")}
                </p>
              ) : null}
            </div>
          </form>
        ) : closing.isPending ? (
          <div className="flex flex-col gap-2" aria-hidden="true">
            <Skeleton className="h-12 w-full" />
            <Skeleton className="h-12 w-full" />
          </div>
        ) : closing.isError ? (
          <p role="alert" className="text-sm text-destructive">
            {errorMessage(t, closing.error)}
          </p>
        ) : (
          <div className="flex flex-col gap-6">
            <People
              people={others}
              choiceOf={choiceOf}
              onChoose={(application, choice) =>
                setChoices((current) => ({ ...current, [application]: choice }))
              }
            />
            {sending.length ? (
              <section className="flex flex-col gap-4 rounded-lg border p-4">
                <div className="flex flex-wrap items-end justify-between gap-3">
                  <h3 className="font-sans text-sm font-medium">
                    {t("terna.decide.email")}
                  </h3>
                  <div className="flex w-56 flex-col gap-1.5">
                    <label
                      htmlFor={ids.when}
                      className="text-xs text-muted-foreground"
                    >
                      {t("emails.when")}
                    </label>
                    <ChoiceSelect
                      id={ids.when}
                      value={when}
                      onChange={setWhen}
                      choices={(
                        ["now", "tomorrow", "inThreeDays"] as const
                      ).map((value) => ({
                        value,
                        label: t(`emails.${value}`),
                      }))}
                    />
                  </div>
                </div>
                {drafts
                  .filter((draft) => languages.has(draft.language))
                  .map((draft) => (
                    <DraftEditor
                      key={draft.language}
                      draft={draft}
                      several={languages.size > 1}
                      onChange={(next) =>
                        setEdited((current) => ({
                          ...current,
                          [next.language]: next,
                        }))
                      }
                    />
                  ))}
                <p className="text-xs text-pretty text-faint-foreground">
                  {t("terna.decide.variablesHint", {
                    variable: t("emails.data.candidate_first_name"),
                  })}
                </p>
              </section>
            ) : null}
            <p
              role="status"
              className="text-sm text-pretty text-muted-foreground"
            >
              {t("terna.decide.summary", {
                name:
                  data.finalists.find((f) => f.application === chosen)
                    ?.candidate ?? "",
              })}{" "}
              {t("terna.decide.summarySend", { count: sending.length })}{" "}
              {t("terna.decide.summarySkip", { count: skipping.length })}
            </p>
          </div>
        )}

        {decide.isError ? (
          <p role="alert" className="text-sm text-destructive">
            {errorMessage(t, decide.error)}
          </p>
        ) : null}

        <DialogFooter>
          {step === 1 ? (
            <>
              <Button variant="ghost" onClick={() => onOpenChange(false)}>
                {t("terna.decide.cancel")}
              </Button>
              <Button type="submit" form={ids.chosen}>
                {t("terna.decide.next")}
                <ArrowRightIcon data-icon="inline-end" aria-hidden="true" />
              </Button>
            </>
          ) : (
            <>
              <Button variant="ghost" onClick={() => setStep(1)}>
                <ArrowLeftIcon data-icon="inline-start" aria-hidden="true" />
                {t("terna.decide.back")}
              </Button>
              <Button
                disabled={
                  decide.isPending || closing.isPending || closing.isError
                }
                onClick={() => decide.mutate()}
              >
                {decide.isPending
                  ? t("terna.decide.deciding")
                  : t("terna.decide.confirm")}
              </Button>
            </>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

function People({
  people,
  choiceOf,
  onChoose,
}: {
  people: Closing["people"]
  choiceOf: (application: number) => Choice
  onChoose: (application: number, choice: Choice) => void
}) {
  const { t } = useTranslation()
  const stageLabel = useStageLabel()
  if (people.length === 0) {
    return (
      <p className="text-sm text-muted-foreground">
        {t("terna.decide.nobody")}
      </p>
    )
  }
  return (
    <section className="flex flex-col gap-2">
      <h3 className="font-sans text-sm font-medium">
        {t("terna.decide.others", { count: people.length })}
      </h3>
      <ul className="flex flex-col divide-y rounded-lg border">
        {people.map((person) => (
          <li
            key={person.application}
            className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 px-3 py-2"
          >
            <span className="flex min-w-0 flex-col">
              <span className="truncate text-sm font-medium">
                {person.candidate}
              </span>
              <span className="text-xs text-faint-foreground">
                {person.finalist ? `${t("terna.decide.finalist")} · ` : ""}
                {stageLabel({
                  name: person.stage.name,
                  kind: person.stage.kind as StageKind,
                })}
              </span>
            </span>
            <ToggleGroup
              value={[choiceOf(person.application)]}
              onValueChange={(next) => {
                if (next[0]) onChoose(person.application, next[0] as Choice)
              }}
              aria-label={t("terna.decide.closeFor", {
                name: person.candidate,
              })}
              variant="outline"
              size="sm"
              spacing={0}
            >
              <ToggleGroupItem
                value="send"
                className="h-8 px-2.5 text-xs text-muted-foreground data-pressed:bg-secondary data-pressed:text-foreground"
              >
                <MailIcon aria-hidden="true" />
                {t("terna.decide.send")}
              </ToggleGroupItem>
              <ToggleGroupItem
                value="skip"
                className="h-8 px-2.5 text-xs text-muted-foreground data-pressed:bg-secondary data-pressed:text-foreground"
              >
                <MailXIcon aria-hidden="true" />
                {t("terna.decide.skip")}
              </ToggleGroupItem>
            </ToggleGroup>
          </li>
        ))}
      </ul>
    </section>
  )
}

function DraftEditor({
  draft,
  several,
  onChange,
}: {
  draft: ClosingDraft
  several: boolean
  onChange: (next: ClosingDraft) => void
}) {
  const { t } = useTranslation()
  const language = t(`language.${draft.language}`)
  const labels = {
    subject: several
      ? t("terna.decide.inLanguage", { label: t("emails.subject"), language })
      : t("emails.subject"),
    body: several
      ? t("terna.decide.inLanguage", { label: t("emails.body"), language })
      : t("emails.body"),
  }
  return (
    <div className="flex flex-col gap-3" lang={draft.language}>
      {several ? (
        <p className="text-xs font-medium text-muted-foreground">{language}</p>
      ) : null}
      <div className="flex flex-col gap-1.5">
        <span aria-hidden="true" className="text-sm font-medium">
          {labels.subject}
        </span>
        <TokenField
          value={draft.subject}
          onChange={(subject) => onChange({ ...draft, subject })}
          variables={PERSON_VARIABLES}
          label={labels.subject}
          className={FIELD}
        />
      </div>
      <div className="flex flex-col gap-1.5">
        <span aria-hidden="true" className="text-sm font-medium">
          {labels.body}
        </span>
        <TokenField
          value={draft.body}
          onChange={(body) => onChange({ ...draft, body })}
          variables={PERSON_VARIABLES}
          label={labels.body}
          multiline
          className={cn(FIELD, "min-h-40")}
        />
        <UnknownData
          text={`${draft.subject}\n${draft.body}`}
          variables={PERSON_VARIABLES}
        />
      </div>
    </div>
  )
}
