import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import {
  ArrowLeftIcon,
  ArrowRightIcon,
  CheckIcon,
  CircleAlertIcon,
  SendIcon,
} from "lucide-react"
import { useEffect, useId, useRef, useState } from "react"
import { useTranslation } from "react-i18next"
import { useParams } from "react-router"

import type { AnswerFormat } from "@/api/answers"
import { ApiError, errorMessage } from "@/api/errors"
import {
  answersPageQuery,
  saveRecording,
  saveText,
  startAnswering,
  startTake,
  submitAnswers,
  type AnswersPage,
  type PageQuestion,
} from "@/api/public-answers"
import { Recorder, type Recording } from "@/components/answers/recorder"
import { FORMAT_ICONS } from "@/components/jobs/questions-editor"
import { LanguageMenu } from "@/components/language-menu"
import { ThemeMenu } from "@/components/theme-menu"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import { Textarea } from "@/components/ui/textarea"
import { useDocumentTitle } from "@/hooks/use-document-title"
import { clockTime, shortDate } from "@/lib/format"

/**
 * Where a candidate answers a job's questions, from the private link in their
 * email: no account, no app to install. Calm on purpose: time to prepare, a
 * look at yourself before recording, and another take when allowed.
 */
export function AnswersPage() {
  const { t } = useTranslation()
  const { token = "" } = useParams()
  const page = useQuery(answersPageQuery(token))
  useDocumentTitle(
    page.data
      ? t("respond.title", { job: page.data.job.title })
      : t("respond.titleShort")
  )

  return (
    <div className="flex min-h-svh flex-col">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:fixed focus:top-3 focus:left-3 focus:z-50 focus:rounded-md focus:bg-background focus:px-3 focus:py-2 focus:ring-2 focus:ring-ring"
      >
        {t("a11y.skipToContent")}
      </a>
      <header className="border-b">
        <div className="mx-auto flex h-16 w-full max-w-2xl items-center justify-between gap-4 px-6">
          {page.data ? (
            <span
              translate="no"
              className="truncate font-heading text-[17px] font-semibold tracking-[-0.02em]"
            >
              {page.data.company.name}
            </span>
          ) : (
            <span />
          )}
          <div className="flex items-center gap-1">
            <LanguageMenu />
            <ThemeMenu />
          </div>
        </div>
      </header>
      <main
        id="main"
        tabIndex={-1}
        className="mx-auto w-full max-w-2xl flex-1 px-6 py-10"
      >
        {page.isPending ? (
          <div className="flex flex-col gap-4" aria-hidden="true">
            <Skeleton className="h-8 w-2/3" />
            <Skeleton className="h-4 w-full" />
            <Skeleton className="h-40 w-full" />
          </div>
        ) : page.isError ? (
          <Unavailable error={page.error} />
        ) : (
          <Flow token={token} data={page.data} />
        )}
      </main>
    </div>
  )
}

function Unavailable({ error }: { error: Error }) {
  const { t } = useTranslation()
  const expired = error instanceof ApiError && error.status === 410
  return (
    <div role="alert" className="flex flex-col gap-2">
      <h1 className="text-2xl font-semibold tracking-[-0.025em]">
        {expired ? t("respond.expiredTitle") : t("respond.missingTitle")}
      </h1>
      <p className="text-pretty text-muted-foreground">
        {expired ? t("respond.expiredHint") : t("respond.missingHint")}
      </p>
    </div>
  )
}

function Flow({ token, data }: { token: string; data: AnswersPage }) {
  const { t, i18n } = useTranslation()
  const queryClient = useQueryClient()
  const key = answersPageQuery(token).queryKey
  const update = (next: AnswersPage) => queryClient.setQueryData(key, next)
  const [step, setStep] = useState<number | "review" | null>(
    data.status === "invited" ? null : 0
  )
  const heading = useRef<HTMLHeadingElement>(null)

  const start = useMutation({
    mutationFn: () => startAnswering(token),
    onSuccess: (next) => {
      update(next)
      setStep(0)
    },
  })
  const submit = useMutation({
    mutationFn: () => submitAnswers(token),
    onSuccess: update,
  })

  // Each step is a new screen: move focus to its heading, like a page change.
  useEffect(() => {
    heading.current?.focus()
  }, [step])

  if (data.status === "submitted") {
    return (
      <div className="flex flex-col gap-3">
        <span className="grid size-10 place-items-center rounded-full bg-primary text-primary-foreground">
          <CheckIcon aria-hidden="true" className="size-5" strokeWidth={3} />
        </span>
        <h1
          ref={heading}
          tabIndex={-1}
          className="text-2xl font-semibold tracking-[-0.025em] outline-none"
        >
          {t("respond.sentTitle")}
        </h1>
        <p className="text-pretty text-muted-foreground">
          {t("respond.sentHint", { company: data.company.name })}
        </p>
      </div>
    )
  }

  const total = data.questions.length
  const answered = data.questions.filter((q) => q.answer).length

  if (step === null) {
    const minutes = Math.max(
      1,
      Math.round(
        data.questions.reduce(
          (sum, q) => sum + q.prep_seconds + Math.min(q.max_seconds, 180),
          0
        ) / 60
      )
    )
    return (
      <div className="flex flex-col gap-6">
        <div className="flex flex-col gap-2">
          <p className="text-sm text-muted-foreground">{data.job.title}</p>
          <h1
            ref={heading}
            tabIndex={-1}
            className="text-[28px] leading-tight font-semibold tracking-[-0.03em] outline-none"
          >
            {t("respond.hello", { name: data.first_name })}
          </h1>
          <p className="text-pretty text-muted-foreground">
            {t("respond.intro", {
              count: total,
              minutes,
              company: data.company.name,
            })}
          </p>
        </div>
        <ul className="flex flex-col gap-2 text-sm text-muted-foreground">
          <li>{t("respond.tips.formats")}</li>
          <li>{t("respond.tips.prepare")}</li>
          <li>{t("respond.tips.pause")}</li>
          <li>
            {t("respond.tips.until", {
              date: shortDate(data.expires_at, i18n.language),
            })}
          </li>
        </ul>
        <p className="text-xs text-pretty text-faint-foreground">
          {t("respond.privacy")}
        </p>
        <div>
          <Button onClick={() => start.mutate()} disabled={start.isPending}>
            {t("respond.begin")}
            <ArrowRightIcon data-icon="inline-end" aria-hidden="true" />
          </Button>
        </div>
        {start.isError ? (
          <p role="alert" className="text-sm text-destructive">
            {errorMessage(t, start.error)}
          </p>
        ) : null}
      </div>
    )
  }

  if (step === "review") {
    return (
      <div className="flex flex-col gap-6">
        <h1
          ref={heading}
          tabIndex={-1}
          className="text-2xl font-semibold tracking-[-0.025em] outline-none"
        >
          {t("respond.reviewTitle")}
        </h1>
        <ol className="flex flex-col divide-y rounded-xl border">
          {data.questions.map((question, index) => (
            <li
              key={question.id}
              className="flex items-center justify-between gap-3 px-4 py-3"
            >
              <span className="min-w-0 text-sm text-pretty">
                <span className="mr-2 font-mono text-xs text-faint-foreground tabular-nums">
                  {index + 1}
                </span>
                {question.text}
              </span>
              <span className="flex shrink-0 items-center gap-2 text-xs">
                {question.answer ? (
                  <span className="flex items-center gap-1 text-foreground">
                    <CheckIcon aria-hidden="true" className="size-3.5" />
                    {t(`answers.format.${question.answer.format}`)}
                  </span>
                ) : (
                  <span className="text-destructive">
                    {t("respond.missing")}
                  </span>
                )}
                <Button
                  variant="ghost"
                  size="xs"
                  onClick={() => setStep(index)}
                >
                  {question.answer ? t("respond.change") : t("respond.answer")}
                </Button>
              </span>
            </li>
          ))}
        </ol>
        <div className="flex flex-wrap items-center gap-3">
          <Button
            onClick={() => submit.mutate()}
            disabled={submit.isPending || answered < total}
          >
            <SendIcon data-icon="inline-start" aria-hidden="true" />
            {t("respond.send")}
          </Button>
          <span className="text-xs text-muted-foreground">
            {t("respond.progress", { answered, total })}
          </span>
        </div>
        {submit.isError ? (
          <p role="alert" className="text-sm text-destructive">
            {errorMessage(t, submit.error)}
          </p>
        ) : null}
      </div>
    )
  }

  const question = data.questions[step]
  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-col gap-2">
        <p className="font-mono text-xs text-muted-foreground tabular-nums">
          {t("respond.counter", { n: step + 1, total })}
        </p>
        <h1
          ref={heading}
          tabIndex={-1}
          className="text-[22px] leading-snug font-semibold tracking-[-0.02em] text-pretty outline-none"
        >
          {question.text}
        </h1>
      </div>
      <QuestionAnswer
        key={question.id}
        token={token}
        question={question}
        onSaved={update}
      />
      <nav
        aria-label={t("respond.navigation")}
        className="flex items-center justify-between gap-3 border-t pt-4"
      >
        <Button
          variant="ghost"
          disabled={step === 0}
          onClick={() => setStep(step - 1)}
        >
          <ArrowLeftIcon data-icon="inline-start" aria-hidden="true" />
          {t("respond.previous")}
        </Button>
        <Button
          variant={question.answer ? "default" : "outline"}
          onClick={() => setStep(step + 1 < total ? step + 1 : "review")}
        >
          {step + 1 < total ? t("respond.next") : t("respond.toReview")}
          <ArrowRightIcon data-icon="inline-end" aria-hidden="true" />
        </Button>
      </nav>
    </div>
  )
}

function QuestionAnswer({
  token,
  question,
  onSaved,
}: {
  token: string
  question: PageQuestion
  onSaved: (page: AnswersPage) => void
}) {
  const { t } = useTranslation()
  const ids = { text: useId(), hint: useId() }
  const [format, setFormat] = useState<AnswerFormat>(
    question.answer?.format ?? question.formats[0]
  )
  const [text, setText] = useState(
    question.answer?.format === "text" ? question.answer.text : ""
  )
  const [progress, setProgress] = useState(0)
  const [recording, setRecording] = useState(
    !question.answer || question.answer.format === "text"
  )
  // A take started here: keep the recorder even when it was the last one.
  const [live, setLive] = useState(false)
  const takesLeft = question.attempts - question.takes_used

  const written = useMutation({
    mutationFn: () => saveText(token, question.id, text.trim()),
    onSuccess: onSaved,
  })
  const take = useMutation({
    mutationFn: (fmt: Recording["format"]) =>
      startTake(token, question.id, fmt),
    onSuccess: (page) => {
      onSaved(page)
      setLive(true)
    },
  })
  const recorded = useMutation({
    mutationFn: (take: Recording) =>
      saveRecording(token, question.id, take, setProgress),
    onSuccess: (page) => {
      onSaved(page)
      setRecording(false)
      setLive(false)
    },
  })
  const error = written.error ?? take.error ?? recorded.error

  return (
    <div className="flex flex-col gap-4">
      {question.formats.length > 1 ? (
        <fieldset className="flex flex-col gap-2">
          <legend className="mb-1 text-sm font-medium">
            {t("respond.how")}
          </legend>
          <div className="flex flex-wrap gap-1.5">
            {question.formats.map((option) => {
              const Icon = FORMAT_ICONS[option]
              return (
                <label
                  key={option}
                  className="flex h-9 cursor-pointer items-center gap-2 rounded-md border px-3 text-sm transition-colors hover:bg-muted has-checked:border-primary-edge has-checked:bg-muted has-focus-visible:ring-2 has-focus-visible:ring-ring"
                >
                  <input
                    type="radio"
                    name={`format-${question.id}`}
                    className="sr-only"
                    checked={format === option}
                    onChange={() => setFormat(option)}
                  />
                  <Icon aria-hidden="true" className="size-4" />
                  {t(`answers.format.${option}`)}
                </label>
              )
            })}
          </div>
        </fieldset>
      ) : null}

      {format === "text" ? (
        <form
          className="flex flex-col gap-2"
          onSubmit={(event) => {
            event.preventDefault()
            if (text.trim()) written.mutate()
          }}
        >
          <label htmlFor={ids.text} className="sr-only">
            {t("respond.yourAnswer")}
          </label>
          <Textarea
            id={ids.text}
            value={text}
            onChange={(event) => setText(event.target.value)}
            maxLength={question.max_chars}
            rows={8}
            aria-describedby={ids.hint}
          />
          <div className="flex items-center justify-between gap-3">
            <span
              id={ids.hint}
              className="font-mono text-xs text-faint-foreground tabular-nums"
            >
              {t("respond.chars", {
                count: text.length,
                max: question.max_chars,
              })}
            </span>
            <Button type="submit" disabled={written.isPending || !text.trim()}>
              {question.answer?.format === "text"
                ? t("respond.update")
                : t("respond.save")}
            </Button>
          </div>
          {written.isSuccess ? (
            <p role="status" className="text-sm text-muted-foreground">
              {t("respond.saved")}
            </p>
          ) : null}
        </form>
      ) : question.answer && question.answer.format === format && !recording ? (
        <div className="flex flex-col gap-3 rounded-xl border p-4">
          <p role="status" className="flex items-center gap-2 text-sm">
            <CheckIcon aria-hidden="true" className="size-4" />
            {t("respond.recordingSaved", {
              time: clockTime(question.answer.duration_seconds),
            })}
          </p>
          {question.answer.media_url ? (
            format === "video" ? (
              <video
                src={question.answer.media_url}
                controls
                playsInline
                className="aspect-video w-full rounded-lg bg-muted"
              />
            ) : (
              <audio
                src={question.answer.media_url}
                controls
                className="w-full"
              />
            )
          ) : null}
          {takesLeft > 0 ? (
            <div>
              <Button
                variant="outline"
                size="sm"
                onClick={() => setRecording(true)}
              >
                {t("respond.recordAgain", { count: takesLeft })}
              </Button>
            </div>
          ) : null}
        </div>
      ) : takesLeft > 0 || live ? (
        <Recorder
          key={format}
          format={format}
          prepSeconds={question.prep_seconds}
          maxSeconds={question.max_seconds}
          takesLeft={takesLeft}
          saving={recorded.isPending}
          onTake={() => take.mutateAsync(format)}
          onSave={(recording) => recorded.mutate(recording)}
        />
      ) : (
        <p className="text-sm text-pretty text-muted-foreground">
          {question.answer ? t("respond.noTakes") : t("respond.noTakesLost")}
        </p>
      )}

      {recorded.isPending ? (
        <div
          role="status"
          className="flex items-center gap-3 text-sm text-muted-foreground"
        >
          <span
            className="h-1.5 w-40 overflow-hidden rounded-full bg-foreground/10"
            aria-hidden="true"
          >
            <span
              className="block h-full bg-primary transition-[width]"
              style={{ width: `${Math.round(progress * 100)}%` }}
            />
          </span>
          {t("respond.uploading", { percent: Math.round(progress * 100) })}
        </div>
      ) : null}
      {error ? (
        <p
          role="alert"
          className="flex items-center gap-2 text-sm text-destructive"
        >
          <CircleAlertIcon aria-hidden="true" className="size-4" />
          {errorMessage(t, error)}
        </p>
      ) : null}
    </div>
  )
}
