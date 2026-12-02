import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { CheckIcon } from "lucide-react"
import { useEffect, useId, useRef, useState, type FormEvent } from "react"
import { useTranslation } from "react-i18next"

import { ApiError, errorMessage } from "@/api/errors"
import {
  correctScorecard,
  myScorecardQuery,
  RECOMMENDATIONS,
  saveDraft,
  SCORES,
  submitScorecard,
  type Rating,
  type Recommendation,
  type Scorecard,
  type ScorecardInput,
} from "@/api/scorecards"
import { useSession } from "@/auth/session"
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
import { Textarea } from "@/components/ui/textarea"
import { cn } from "@/lib/utils"

// Writing pauses this long before the draft is saved.
const SAVE_AFTER_MS = 800

type Missing = { ratings: Record<string, string>; recommendation: boolean }

/**
 * One interviewer's scorecard for one interview: every competency from 1 to 4
 * with the evidence for it, and a recommendation. Saved as it's written; sent
 * once; corrected later only with a reason, and the earlier version kept.
 */
export function ScorecardDialog({
  interviewId,
  title,
  onClose,
  onSent,
}: {
  interviewId: string
  title: string
  onClose: () => void
  onSent: () => void
}) {
  const { t } = useTranslation()
  const { session } = useSession()
  const companyId = session?.company.id ?? ""
  const card = useQuery(myScorecardQuery(companyId, interviewId))

  return (
    <Dialog open onOpenChange={(open) => (open ? null : onClose())}>
      <DialogContent className="max-h-[calc(100svh-2rem)] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>{t("scorecards.title", { title })}</DialogTitle>
          <DialogDescription>{t("scorecards.description")}</DialogDescription>
        </DialogHeader>
        {card.isPending ? (
          <Skeleton className="h-80 w-full" />
        ) : card.isError ? (
          <p role="alert" className="text-sm text-destructive">
            {errorMessage(t, card.error)}
          </p>
        ) : (
          <ScorecardForm
            key={card.data.id}
            companyId={companyId}
            interviewId={interviewId}
            initial={card.data}
            onClose={onClose}
            onSent={onSent}
          />
        )}
      </DialogContent>
    </Dialog>
  )
}

function ScorecardForm({
  companyId,
  interviewId,
  initial,
  onClose,
  onSent,
}: {
  companyId: string
  interviewId: string
  initial: Scorecard
  onClose: () => void
  onSent: () => void
}) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const key = myScorecardQuery(companyId, interviewId).queryKey
  const sent = initial.status === "submitted"
  const [correcting, setCorrecting] = useState(false)
  const editable = !sent || correcting
  const [ratings, setRatings] = useState<Rating[]>(initial.ratings)
  const [recommendation, setRecommendation] = useState(initial.recommendation)
  const [summary, setSummary] = useState(initial.summary)
  const [reason, setReason] = useState("")
  const [missing, setMissing] = useState<Missing | null>(null)
  const reasonId = useId()
  const touched = useRef(false)

  const body = (): ScorecardInput => ({
    ratings: ratings.map(({ competency, score, justification }) => ({
      competency,
      score,
      justification,
    })),
    recommendation,
    summary,
  })

  const draft = useMutation({
    mutationFn: () => saveDraft(interviewId, body()),
    onSuccess: (saved) => queryClient.setQueryData(key, saved),
  })
  const send = useMutation({
    mutationFn: () =>
      correcting
        ? correctScorecard(interviewId, { ...body(), reason })
        : submitScorecard(interviewId, body()),
    onSuccess: (saved) => {
      queryClient.setQueryData(key, saved)
      onSent()
      onClose()
    },
    onError: (error) => {
      if (error instanceof ApiError && error.code === "scorecard_incomplete") {
        const details = error.body as {
          ratings?: Record<string, string>
          recommendation?: string
        }
        setMissing({
          ratings: details.ratings ?? {},
          recommendation: details.recommendation === "missing",
        })
      }
    },
  })

  // Drafts save themselves a moment after the last change.
  const { mutate: saveNow } = draft
  useEffect(() => {
    if (sent || !touched.current) return
    const timer = window.setTimeout(() => saveNow(), SAVE_AFTER_MS)
    return () => window.clearTimeout(timer)
  }, [ratings, recommendation, summary, sent, saveNow])

  function change(patch: () => void) {
    touched.current = true
    patch()
  }

  function submit(event: FormEvent) {
    event.preventDefault()
    send.mutate()
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-6">
      {ratings.length === 0 ? (
        <p className="text-sm text-pretty text-muted-foreground">
          {t("scorecards.noCompetencies")}
        </p>
      ) : null}
      {ratings.map((rating, index) => (
        <RatingField
          key={rating.competency}
          rating={rating}
          disabled={!editable}
          missing={missing?.ratings[String(rating.competency)]}
          onChange={(next) =>
            change(() =>
              setRatings((current) =>
                current.map((item, i) =>
                  i === index ? { ...item, ...next } : item
                )
              )
            )
          }
        />
      ))}

      <fieldset className="flex flex-col gap-2" disabled={!editable}>
        <legend className="mb-1 text-sm font-medium">
          {t("scorecards.recommendation")}
        </legend>
        <div
          className={cn(
            "grid grid-cols-2 gap-1.5 sm:grid-cols-4",
            missing?.recommendation && "rounded-lg ring-2 ring-destructive/60"
          )}
        >
          {RECOMMENDATIONS.map((value) => (
            <label
              key={value}
              className="flex cursor-pointer items-center justify-center rounded-md border px-2 py-2 text-sm transition-colors hover:border-foreground/40 has-checked:border-foreground has-checked:bg-foreground has-checked:text-background has-focus-visible:ring-2 has-focus-visible:ring-ring has-disabled:cursor-default"
            >
              <input
                type="radio"
                name="recommendation"
                value={value}
                checked={recommendation === value}
                onChange={() => change(() => setRecommendation(value))}
                className="sr-only"
              />
              {t(`scorecards.recommendations.${value as Recommendation}`)}
            </label>
          ))}
        </div>
      </fieldset>

      <div className="flex flex-col gap-1.5">
        <label htmlFor={`${reasonId}-summary`} className="text-sm font-medium">
          {t("scorecards.summary")}
        </label>
        <Textarea
          id={`${reasonId}-summary`}
          value={summary}
          disabled={!editable}
          maxLength={3000}
          rows={3}
          onChange={(event) => change(() => setSummary(event.target.value))}
          placeholder={t("scorecards.summaryPlaceholder")}
        />
      </div>

      {correcting ? (
        <div className="flex flex-col gap-1.5">
          <label htmlFor={reasonId} className="text-sm font-medium">
            {t("scorecards.reason")}
          </label>
          <Input
            id={reasonId}
            value={reason}
            required
            maxLength={500}
            autoComplete="off"
            onChange={(event) => setReason(event.target.value)}
            placeholder={t("scorecards.reasonPlaceholder")}
          />
        </div>
      ) : null}

      {send.isError ? (
        <p role="alert" className="text-sm text-destructive">
          {errorMessage(t, send.error)}
        </p>
      ) : null}

      <DialogFooter className="items-center">
        {!sent ? (
          <span
            role="status"
            className="mr-auto flex items-center gap-1.5 text-xs text-faint-foreground"
          >
            {draft.isPending ? (
              t("scorecards.saving")
            ) : draft.isSuccess ? (
              <>
                <CheckIcon aria-hidden="true" className="size-3.5" />
                {t("scorecards.saved")}
              </>
            ) : null}
          </span>
        ) : null}
        <Button type="button" variant="ghost" onClick={onClose}>
          {t("scorecards.close")}
        </Button>
        {sent && !correcting ? (
          <Button
            type="button"
            variant="outline"
            onClick={() => setCorrecting(true)}
          >
            {t("scorecards.correct")}
          </Button>
        ) : (
          <Button type="submit" disabled={send.isPending}>
            {send.isPending
              ? t("scorecards.sending")
              : correcting
                ? t("scorecards.sendCorrection")
                : t("scorecards.send")}
          </Button>
        )}
      </DialogFooter>
    </form>
  )
}

function RatingField({
  rating,
  disabled,
  missing,
  onChange,
}: {
  rating: Rating
  disabled: boolean
  missing?: string
  onChange: (next: Partial<Rating>) => void
}) {
  const { t } = useTranslation()
  const ids = { guidance: useId(), why: useId(), error: useId() }
  const name = `score-${rating.competency}`

  return (
    <fieldset
      disabled={disabled}
      aria-describedby={rating.guidance ? ids.guidance : undefined}
      className="flex flex-col gap-2.5 rounded-lg border p-4"
    >
      <legend className="sr-only">{rating.name}</legend>
      <div aria-hidden="true" className="flex flex-col gap-0.5">
        <span className="text-sm font-medium">{rating.name}</span>
      </div>
      {rating.guidance ? (
        <p
          id={ids.guidance}
          className="-mt-1.5 text-xs text-pretty text-muted-foreground"
        >
          {rating.guidance}
        </p>
      ) : null}
      <div
        role="radiogroup"
        aria-label={t("scorecards.scoreFor", { name: rating.name })}
        className={cn(
          "grid grid-cols-4 gap-1.5",
          missing === "score" && "rounded-lg ring-2 ring-destructive/60"
        )}
      >
        {SCORES.map((score) => (
          <label
            key={score}
            className="flex cursor-pointer flex-col items-center gap-0.5 rounded-md border px-1 py-1.5 text-center transition-colors hover:border-foreground/40 has-checked:border-foreground has-checked:bg-foreground has-checked:text-background has-focus-visible:ring-2 has-focus-visible:ring-ring has-disabled:cursor-default"
          >
            <input
              type="radio"
              name={name}
              value={score}
              checked={rating.score === score}
              onChange={() => onChange({ score })}
              className="sr-only"
            />
            <span className="font-mono text-sm tabular-nums">{score}</span>
            <span className="text-[11px] leading-tight">
              {t(`scorecards.scale.s${score}`)}
            </span>
          </label>
        ))}
      </div>
      <label htmlFor={ids.why} className="sr-only">
        {t("scorecards.justificationFor", { name: rating.name })}
      </label>
      <Textarea
        id={ids.why}
        value={rating.justification ?? ""}
        rows={2}
        maxLength={2000}
        aria-invalid={missing === "justification" || undefined}
        aria-describedby={missing ? ids.error : undefined}
        onChange={(event) => onChange({ justification: event.target.value })}
        placeholder={t("scorecards.justificationPlaceholder")}
      />
      {missing ? (
        <p id={ids.error} className="text-xs text-destructive">
          {missing === "score"
            ? t("scorecards.missingScore")
            : t("scorecards.missingJustification")}
        </p>
      ) : null}
    </fieldset>
  )
}
