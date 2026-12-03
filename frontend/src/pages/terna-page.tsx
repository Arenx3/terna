import {
  useMutation,
  useQuery,
  useQueryClient,
  type QueryKey,
} from "@tanstack/react-query"
import {
  ArrowLeftIcon,
  CircleAlertIcon,
  ClockIcon,
  GavelIcon,
  PrinterIcon,
  SearchXIcon,
  Share2Icon,
  UsersIcon,
} from "lucide-react"
import { useState } from "react"
import { useTranslation } from "react-i18next"
import { Link, useParams } from "react-router"

import { jobApplicationsQuery } from "@/api/applications"
import { ApiError, errorMessage } from "@/api/errors"
import {
  asInput,
  saveFinalists,
  sharedShortlistQuery,
  shortlistQuery,
  type FinalistInput,
  type Shortlist,
} from "@/api/shortlists"
import { useRole } from "@/auth/roles"
import { useSession } from "@/auth/session"
import { JobTabs } from "@/components/jobs/job-tabs"
import { DecideDialog } from "@/components/terna/decide-dialog"
import { ShareDialog } from "@/components/terna/share-dialog"
import { TernaTable, type TernaEdits } from "@/components/terna/terna-table"
import { Button } from "@/components/ui/button"
import {
  Empty,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
} from "@/components/ui/empty"
import { Skeleton } from "@/components/ui/skeleton"
import { useDocumentTitle } from "@/hooks/use-document-title"
import { relativeTime, shortDate } from "@/lib/format"

/** The terna of a job, where the recruiter builds it. */
export function JobTernaPage() {
  const { jobId = "" } = useParams()
  const { session } = useSession()
  const query = shortlistQuery(session?.company.id ?? "", jobId)
  return <Terna jobId={jobId} queryKey={query.queryKey} query={query} />
}

/** The terna as shared: the same page, through its signed link. */
export function SharedTernaPage() {
  const { token = "" } = useParams()
  const { session } = useSession()
  const query = sharedShortlistQuery(session?.company.id ?? "", token)
  return <Terna queryKey={query.queryKey} query={query} />
}

function Terna({
  jobId,
  queryKey,
  query,
}: {
  jobId?: string
  queryKey: QueryKey
  query:
    ReturnType<typeof shortlistQuery> | ReturnType<typeof sharedShortlistQuery>
}) {
  const { t } = useTranslation()
  const terna = useQuery(query)
  useDocumentTitle(
    terna.data
      ? `${t("terna.title")} · ${terna.data.job.title}`
      : t("terna.title")
  )

  if (terna.isPending) return <TernaSkeleton />
  if (terna.isError) {
    const status = terna.error instanceof ApiError ? terna.error.status : 0
    const [Icon, title, hint] =
      status === 410
        ? [ClockIcon, t("terna.expired"), t("terna.expiredHint")]
        : status === 404
          ? jobId
            ? [UsersIcon, t("terna.notShared"), t("terna.notSharedHint")]
            : [SearchXIcon, t("terna.notFound"), t("terna.notFoundHint")]
          : [CircleAlertIcon, t("terna.error"), ""]
    return (
      <div className="flex flex-col gap-6">
        {jobId ? <Back /> : null}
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
      </div>
    )
  }
  return (
    <TernaView data={terna.data} queryKey={queryKey} inJob={Boolean(jobId)} />
  )
}

function Back() {
  const { t } = useTranslation()
  return (
    <Link
      to="/jobs"
      data-print="hide"
      className="inline-flex w-fit items-center gap-1.5 rounded-md text-sm text-muted-foreground transition-colors hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
    >
      <ArrowLeftIcon aria-hidden="true" className="size-4" />
      {t("jobs.editor.back")}
    </Link>
  )
}

function TernaView({
  data,
  queryKey,
  inJob,
}: {
  data: Shortlist
  queryKey: QueryKey
  inJob: boolean
}) {
  const { t, i18n } = useTranslation()
  const { session } = useSession()
  const { canSeeJobs } = useRole()
  const queryClient = useQueryClient()
  const companyId = session?.company.id ?? ""
  const jobId = data.job.id
  const [sharing, setSharing] = useState(false)
  const [deciding, setDeciding] = useState(false)
  const candidates = useQuery({
    ...jobApplicationsQuery(companyId, jobId),
    enabled: data.can_edit,
  })

  const save = useMutation({
    mutationFn: (next: FinalistInput[]) => saveFinalists(jobId, next),
    onSuccess: (next) => queryClient.setQueryData(queryKey, next),
  })
  const current = asInput(data.finalists)
  const edits: TernaEdits | undefined = data.can_edit
    ? {
        candidates: candidates.data ?? [],
        busy: save.isPending,
        add: (application) =>
          save.mutate([...current, { application, note: "", clips: [] }]),
        remove: (application) =>
          save.mutate(current.filter((f) => f.application !== application)),
        move: (application, by) => {
          const from = current.findIndex((f) => f.application === application)
          const next = [...current]
          const [item] = next.splice(from, 1)
          next.splice(from + by, 0, item)
          save.mutate(next)
        },
        note: (application, note) =>
          save.mutate(
            current.map((f) =>
              f.application === application ? { ...f, note } : f
            )
          ),
        clips: (application, clips) =>
          save.mutate(
            current.map((f) =>
              f.application === application ? { ...f, clips } : f
            )
          ),
      }
    : undefined

  const decision = data.decision
  const chosenName = decision
    ? data.finalists.find((f) => f.application === decision.chosen)?.candidate
    : undefined

  return (
    <div className="flex flex-col gap-6">
      <header className="flex flex-col gap-4">
        {inJob ? <Back /> : null}
        <div className="flex flex-wrap items-end justify-between gap-x-6 gap-y-3">
          <div className="flex min-w-0 flex-col gap-1">
            <p className="text-xs font-medium text-muted-foreground">
              {t("terna.eyebrow")}
            </p>
            <h1 className="min-w-0 text-[28px] leading-tight font-semibold tracking-[-0.03em] break-words">
              {data.job.title}
            </h1>
            <Status data={data} />
          </div>
          <div className="flex flex-wrap items-center gap-2" data-print="hide">
            {data.finalists.length ? (
              <Button variant="ghost" size="sm" onClick={() => window.print()}>
                <PrinterIcon data-icon="inline-start" aria-hidden="true" />
                {t("terna.print")}
              </Button>
            ) : null}
            {data.can_edit && data.finalists.length ? (
              <Button
                variant="outline"
                size="sm"
                onClick={() => setSharing(true)}
              >
                <Share2Icon data-icon="inline-start" aria-hidden="true" />
                {data.shared_at
                  ? t("terna.share.again")
                  : t("terna.share.open")}
              </Button>
            ) : null}
            {data.can_decide ? (
              <Button size="sm" onClick={() => setDeciding(true)}>
                <GavelIcon data-icon="inline-start" aria-hidden="true" />
                {t("terna.decide.open")}
              </Button>
            ) : null}
          </div>
        </div>
        {inJob && canSeeJobs ? (
          <div data-print="hide">
            <JobTabs jobId={jobId} />
          </div>
        ) : null}
      </header>

      {decision ? (
        <section
          aria-label={t("terna.decision.label")}
          className="flex flex-col gap-2 rounded-xl border border-primary-edge/60 bg-card p-4"
        >
          <p className="text-sm">
            <span className="font-medium">
              {t("terna.decision.headline", {
                name: decision.decided_by_name,
                chosen: chosenName ?? "",
              })}
            </span>{" "}
            <span className="text-faint-foreground">
              {relativeTime(decision.decided_at, i18n.language)}
            </span>
          </p>
          <blockquote className="border-l-2 border-primary-edge pl-3 text-sm whitespace-pre-line text-muted-foreground">
            {decision.reason}
          </blockquote>
          <p className="text-xs text-faint-foreground">
            {t("terna.decision.closure", {
              sent: decision.sent,
              skipped: decision.skipped,
            })}
          </p>
        </section>
      ) : null}

      {save.isError ? (
        <p role="alert" className="text-sm text-destructive">
          {errorMessage(t, save.error)}
        </p>
      ) : null}

      {data.finalists.length === 0 && !edits ? (
        <Empty className="mx-auto max-w-md">
          <EmptyHeader>
            <EmptyMedia variant="icon">
              <UsersIcon aria-hidden="true" />
            </EmptyMedia>
            <EmptyTitle>
              <h2>{t("terna.empty")}</h2>
            </EmptyTitle>
          </EmptyHeader>
        </Empty>
      ) : (
        <>
          {data.finalists.length === 0 ? (
            <p className="max-w-prose text-sm text-pretty text-muted-foreground">
              {t("terna.emptyHint")}
            </p>
          ) : null}
          <TernaTable data={data} edits={edits} />
        </>
      )}

      {data.can_edit ? (
        <ShareDialog
          data={data}
          queryKey={queryKey}
          open={sharing}
          onOpenChange={setSharing}
        />
      ) : null}
      {data.can_decide ? (
        <DecideDialog
          data={data}
          open={deciding}
          onOpenChange={setDeciding}
          onDecided={(next) => queryClient.setQueryData(queryKey, next)}
        />
      ) : null}
    </div>
  )
}

function Status({ data }: { data: Shortlist }) {
  const { t, i18n } = useTranslation()
  if (data.status === "decided") {
    return (
      <p className="text-sm text-muted-foreground">
        {t("terna.status.decided")}
      </p>
    )
  }
  if (!data.shared_at || !data.expires_at) {
    return (
      <p className="text-sm text-muted-foreground">{t("terna.status.draft")}</p>
    )
  }
  return (
    <p className="text-sm text-muted-foreground">
      {data.link_expired
        ? t("terna.status.expired", {
            date: shortDate(data.expires_at, i18n.language),
          })
        : t("terna.status.shared", {
            name: data.shared_by_name,
            manager: data.job.hiring_manager ?? t("terna.status.team"),
            date: shortDate(data.expires_at, i18n.language),
          })}
    </p>
  )
}

function TernaSkeleton() {
  return (
    <div className="flex flex-col gap-6" aria-hidden="true">
      <Skeleton className="h-4 w-24" />
      <Skeleton className="h-8 w-80" />
      <div className="grid grid-cols-3 gap-4">
        <Skeleton className="h-64" />
        <Skeleton className="h-64" />
        <Skeleton className="h-64" />
      </div>
    </div>
  )
}
