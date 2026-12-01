import { useQuery } from "@tanstack/react-query"
import {
  ArrowRightIcon,
  CircleAlertIcon,
  ClockIcon,
  EyeOffIcon,
  ScissorsIcon,
  SearchXIcon,
} from "lucide-react"
import { useTranslation } from "react-i18next"
import { Link, useParams } from "react-router"

import { clipQuery } from "@/api/answers"
import { ApiError } from "@/api/errors"
import { useSession } from "@/auth/session"
import { AnswerMedia } from "@/components/answers/answer-media"
import { buttonVariants } from "@/components/ui/button"
import {
  Empty,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
} from "@/components/ui/empty"
import { Skeleton } from "@/components/ui/skeleton"
import { useDocumentTitle } from "@/hooks/use-document-title"
import { clockTime, shortDate } from "@/lib/format"

/**
 * A stretch of an answer someone on the team shared: the moment that proves a
 * point, played on its own, with what was said. The candidate is a link away.
 */
export function ClipPage() {
  const { t, i18n } = useTranslation()
  const { token = "" } = useParams()
  const { session } = useSession()
  const clip = useQuery(clipQuery(session?.company.id ?? "", token))
  useDocumentTitle(t("clipPage.title"))

  if (clip.isPending) {
    return (
      <div
        className="mx-auto flex w-full max-w-3xl flex-col gap-4"
        aria-hidden="true"
      >
        <Skeleton className="h-4 w-32" />
        <Skeleton className="h-8 w-3/4" />
        <Skeleton className="aspect-video w-full" />
      </div>
    )
  }
  if (clip.isError) {
    const status = clip.error instanceof ApiError ? clip.error.status : 0
    const [Icon, title, hint] =
      status === 410
        ? [ClockIcon, t("clipPage.expired"), t("clipPage.expiredHint")]
        : status === 404
          ? [SearchXIcon, t("clipPage.notFound"), t("clipPage.notFoundHint")]
          : [CircleAlertIcon, t("clipPage.error"), ""]
    return (
      <Empty className="mx-auto max-w-md">
        <EmptyHeader>
          <EmptyMedia variant="icon">
            <Icon aria-hidden="true" />
          </EmptyMedia>
          <EmptyTitle>
            <h1>{title}</h1>
          </EmptyTitle>
          {hint ? <EmptyDescription>{hint}</EmptyDescription> : null}
        </EmptyHeader>
      </Empty>
    )
  }

  const data = clip.data
  const stretch = { start: data.start, end: data.end }
  const profile = new URLSearchParams({
    tab: "answers",
    at: String(data.start),
  })
  if (data.question.id !== null)
    profile.set("question", String(data.question.id))

  return (
    <article className="mx-auto flex w-full max-w-3xl flex-col gap-6">
      <header className="flex flex-col gap-3">
        <p className="flex items-center gap-2 text-xs font-medium text-muted-foreground">
          <ScissorsIcon aria-hidden="true" className="size-3.5" />
          {t("clipPage.eyebrow")}
          <span className="font-mono font-normal text-faint-foreground tabular-nums">
            {t("clipPage.stretch", {
              from: clockTime(data.start),
              to: clockTime(data.end),
            })}
          </span>
        </p>
        <h1 className="text-[28px] leading-tight font-semibold tracking-[-0.03em] text-balance">
          {data.question.text}
        </h1>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="text-sm text-pretty text-muted-foreground">
            <span className="font-medium text-foreground">
              {data.candidate}
            </span>
            {" · "}
            <Link
              to={`/jobs/${data.job.id}/answers`}
              className="rounded-sm underline-offset-4 hover:text-foreground hover:underline focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
            >
              {data.job.title}
            </Link>
            {data.question.number ? (
              <> · {t("clipPage.question", { n: data.question.number })}</>
            ) : null}
          </p>
          <Link
            to={`/jobs/${data.job.id}/candidates/${data.application}?${profile}`}
            className={buttonVariants({ variant: "outline", size: "sm" })}
          >
            {t("clipPage.openProfile")}
            <ArrowRightIcon data-icon="inline-end" aria-hidden="true" />
          </Link>
        </div>
        <p className="text-xs text-faint-foreground">
          {t("clipPage.sharedBy", {
            name: data.created_by_name,
            date: shortDate(data.expires_at, i18n.language),
          })}
        </p>
      </header>

      {data.hidden ? (
        <p className="flex items-center gap-2 text-sm text-muted-foreground">
          <EyeOffIcon aria-hidden="true" className="size-4 shrink-0" />
          {t("clipPage.hidden")}
        </p>
      ) : null}

      <AnswerMedia
        answer={data.answer}
        label={data.question.text}
        range={stretch}
      />
    </article>
  )
}
