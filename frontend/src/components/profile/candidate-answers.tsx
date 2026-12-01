import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { SendIcon } from "lucide-react"
import { useEffect, useRef } from "react"
import { useTranslation } from "react-i18next"
import { useSearchParams } from "react-router"

import { answersQuery, inviteToAnswer, type AnswersState } from "@/api/answers"
import { errorMessage } from "@/api/errors"
import type { Profile } from "@/api/profile"
import { useSession } from "@/auth/session"
import { AnswerMedia } from "@/components/answers/answer-media"
import { FORMAT_ICONS } from "@/components/jobs/questions-editor"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import { relativeTime, shortDate } from "@/lib/format"

/**
 * The job's questions and this candidate's answers: invite them, see where they
 * are, read what they wrote, watch and listen to what they recorded.
 */
export function CandidateAnswers({ profile }: { profile: Profile }) {
  const { t } = useTranslation()
  const { session } = useSession()
  const companyId = session?.company.id ?? ""
  const queryClient = useQueryClient()
  const query = answersQuery(companyId, profile.id)
  // A search result opens an answer at the moment something was said.
  const [params] = useSearchParams()
  const openQuestion = Number(params.get("question")) || null
  const openAt = params.has("at") ? Number(params.get("at")) : undefined
  const opened = useRef<HTMLLIElement>(null)
  // While a recording is prepared or transcribed, look again every few seconds.
  const answers = useQuery({
    ...query,
    refetchInterval: (current) =>
      current.state.data?.questions.some(
        (q) =>
          working(q.answer?.media_status) ||
          working(q.answer?.transcript?.status)
      )
        ? 4000
        : false,
  })
  const invite = useMutation({
    mutationFn: () => inviteToAnswer(profile.id),
    onSuccess: (data) => {
      queryClient.setQueryData(query.queryKey, data)
      void queryClient.invalidateQueries({
        queryKey: ["applications", companyId],
      })
    },
  })

  const loaded = answers.isSuccess
  useEffect(() => {
    if (loaded) opened.current?.scrollIntoView({ block: "start" })
  }, [loaded])

  if (answers.isPending) {
    return (
      <div className="flex flex-col gap-3" aria-hidden="true">
        <Skeleton className="h-12 w-full" />
        <Skeleton className="h-20 w-full" />
      </div>
    )
  }
  if (answers.isError) {
    return (
      <p role="alert" className="text-sm text-destructive">
        {t("answers.loadError")}
      </p>
    )
  }

  const data = answers.data
  const canInvite =
    profile.can_manage &&
    data.questions.length > 0 &&
    data.status !== "submitted"

  return (
    <div className="flex flex-col gap-5">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border bg-card p-4">
        <p className="text-sm text-pretty text-muted-foreground">
          <State data={data} />
        </p>
        {canInvite ? (
          <Button
            variant={data.status ? "outline" : "default"}
            size="sm"
            disabled={invite.isPending}
            onClick={() => invite.mutate()}
          >
            <SendIcon data-icon="inline-start" aria-hidden="true" />
            {data.status ? t("answers.resend") : t("answers.invite")}
          </Button>
        ) : null}
      </div>
      {invite.isError ? (
        <p role="alert" className="text-sm text-destructive">
          {errorMessage(t, invite.error)}
        </p>
      ) : null}

      {data.questions.length === 0 ? (
        <p className="text-sm text-muted-foreground">
          {t("answers.noQuestions")}
        </p>
      ) : (
        <ol className="flex flex-col gap-4">
          {data.questions.map((question, index) => (
            <li
              key={question.id}
              ref={question.id === openQuestion ? opened : undefined}
              className="grid scroll-mt-4 grid-cols-[1.25rem_1fr] gap-x-3 gap-y-1.5"
            >
              <span className="pt-px font-mono text-xs text-faint-foreground tabular-nums">
                {index + 1}
              </span>
              <p className="text-sm font-medium text-pretty">{question.text}</p>
              <span />
              <p className="flex items-center gap-2 text-xs text-faint-foreground">
                {question.formats.map((format) => {
                  const Icon = FORMAT_ICONS[format]
                  return (
                    <span key={format} className="flex items-center gap-1">
                      <Icon aria-hidden="true" className="size-3.5" />
                      {t(`answers.format.${format}`)}
                    </span>
                  )
                })}
              </p>
              <span />
              {question.answer?.format === "text" ? (
                <p className="border-l-2 border-border pl-3 text-sm/relaxed text-pretty whitespace-pre-line">
                  {question.answer.text}
                </p>
              ) : question.answer ? (
                <AnswerMedia
                  answer={question.answer}
                  label={t("answers.media.label", { n: index + 1 })}
                  startAt={question.id === openQuestion ? openAt : undefined}
                  share={{ applicationId: profile.id, questionId: question.id }}
                />
              ) : (
                <p className="text-sm text-faint-foreground">
                  {t("answers.notYet")}
                </p>
              )}
            </li>
          ))}
        </ol>
      )}
    </div>
  )
}

const working = (status?: string | null) =>
  status === "pending" || status === "processing"

function State({ data }: { data: AnswersState }) {
  const { t, i18n } = useTranslation()
  if (!data.status) return <>{t("answers.state.none")}</>
  if (data.status === "submitted" && data.submitted_at) {
    return (
      <>
        {t("answers.state.submitted", {
          time: relativeTime(data.submitted_at, i18n.language),
        })}
      </>
    )
  }
  if (data.expired) return <>{t("answers.state.expired")}</>
  return (
    <>
      {t(
        data.status === "started"
          ? "answers.state.started"
          : "answers.state.invited",
        {
          by: data.invited_by || t("audit.system"),
          time: data.invited_at
            ? relativeTime(data.invited_at, i18n.language)
            : "",
          until: data.expires_at
            ? shortDate(data.expires_at, i18n.language)
            : "",
        }
      )}
    </>
  )
}
