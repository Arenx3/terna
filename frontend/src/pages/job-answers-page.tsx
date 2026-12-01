import { keepPreviousData, useQuery } from "@tanstack/react-query"
import {
  ArrowLeftIcon,
  CircleAlertIcon,
  LoaderIcon,
  SearchIcon,
  SparklesIcon,
} from "lucide-react"
import { useEffect, useId, useState } from "react"
import { useTranslation } from "react-i18next"
import { Link, Outlet, useParams, useSearchParams } from "react-router"

import { answersSearchQuery, type SearchResult } from "@/api/answers"
import { jobQuery } from "@/api/jobs"
import { useRole } from "@/auth/roles"
import { useSession } from "@/auth/session"
import { Highlighted } from "@/components/answers/highlighted"
import { JobStatusBadge } from "@/components/jobs/job-status-badge"
import { JobTabs } from "@/components/jobs/job-tabs"
import { Input } from "@/components/ui/input"
import { Skeleton } from "@/components/ui/skeleton"
import { useDocumentTitle } from "@/hooks/use-document-title"
import { clockTime } from "@/lib/format"

// Typing settles before the URL (and the search) follows.
const SETTLE_MS = 300
// How long to keep looking for results by meaning while the ml worker reads the query.
const MEANING_TRIES = 20

/**
 * What a job's candidates said about something, across all their recorded
 * answers: by their words, and by what they meant. Each moment opens the
 * candidate's answer there, the player at that second.
 */
export function JobAnswersPage() {
  const { t } = useTranslation()
  const { jobId = "" } = useParams()
  const { session } = useSession()
  const { canSeeJobs } = useRole()
  const companyId = session?.company.id ?? ""
  const [params, setParams] = useSearchParams()
  const query = (params.get("q") ?? "").trim()
  const [text, setText] = useState(query)
  const inputId = useId()
  const hintId = useId()

  const job = useQuery({ ...jobQuery(companyId, jobId), enabled: canSeeJobs })
  const found = useQuery({
    ...answersSearchQuery(companyId, jobId, query),
    enabled: canSeeJobs && query.length >= 2,
    placeholderData: keepPreviousData,
    refetchInterval: (current) =>
      current.state.data?.meaning === "pending" &&
      current.state.dataUpdateCount < MEANING_TRIES
        ? 1000
        : false,
  })
  useDocumentTitle(
    job.data
      ? `${t("answers.search.title")} · ${job.data.title}`
      : t("answers.search.title")
  )

  // The URL keeps the search: it can be shared, reloaded and gone back to.
  useEffect(() => {
    const next = text.trim()
    if (next === query) return
    const timer = window.setTimeout(() => {
      setParams(next ? { q: next } : {}, { replace: true })
    }, SETTLE_MS)
    return () => window.clearTimeout(timer)
  }, [text, query, setParams])

  if (!canSeeJobs || job.isError) {
    return (
      <p className="text-sm text-muted-foreground">
        {t("jobs.editor.notFound")}
      </p>
    )
  }

  return (
    <div className="flex flex-col gap-6">
      <header className="flex flex-col gap-4">
        <Link
          to="/jobs"
          className="inline-flex w-fit items-center gap-1.5 rounded-md text-sm text-muted-foreground transition-colors hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
        >
          <ArrowLeftIcon aria-hidden="true" className="size-4" />
          {t("jobs.editor.back")}
        </Link>
        {job.data ? (
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <h1 className="min-w-0 text-[28px] leading-tight font-semibold tracking-[-0.03em] break-words">
              {job.data.title}
            </h1>
            <JobStatusBadge status={job.data.status} />
          </div>
        ) : (
          <Skeleton className="h-8 w-72" />
        )}
        <JobTabs jobId={jobId} />
      </header>

      <search className="flex max-w-2xl flex-col gap-2">
        <label htmlFor={inputId} className="text-sm font-medium">
          {t("answers.search.label")}
        </label>
        <div className="relative">
          <SearchIcon
            aria-hidden="true"
            className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-faint-foreground"
          />
          <Input
            id={inputId}
            type="search"
            name="q"
            value={text}
            onChange={(event) => setText(event.target.value)}
            placeholder={t("answers.search.placeholder")}
            autoComplete="off"
            aria-describedby={hintId}
            className="h-10 pl-9 text-base sm:text-sm"
          />
        </div>
        <p id={hintId} className="text-xs text-pretty text-faint-foreground">
          {t("answers.search.hint")}
        </p>
      </search>

      {query.length < 2 ? null : found.isPending ? (
        <ResultsSkeleton />
      ) : found.isError ? (
        <p role="alert" className="flex items-center gap-2 text-sm">
          <CircleAlertIcon
            aria-hidden="true"
            className="size-4 text-destructive"
          />
          {t("answers.search.error")}
        </p>
      ) : (
        <Results
          jobId={jobId}
          query={found.data.query}
          results={found.data.results}
          pending={found.data.meaning === "pending"}
        />
      )}
      <Outlet />
    </div>
  )
}

function ResultsSkeleton() {
  return (
    <div className="flex max-w-3xl flex-col gap-3" aria-hidden="true">
      <Skeleton className="h-5 w-40" />
      <Skeleton className="h-16 w-full" />
      <Skeleton className="h-16 w-full" />
    </div>
  )
}

/** Results by candidate, in the order the best one of each was found. */
function byCandidate(results: SearchResult[]) {
  const groups = new Map<number, SearchResult[]>()
  for (const result of results) {
    const group = groups.get(result.application) ?? []
    group.push(result)
    groups.set(result.application, group)
  }
  return [...groups.values()]
}

function Results({
  jobId,
  query,
  results,
  pending,
}: {
  jobId: string
  query: string
  results: SearchResult[]
  pending: boolean
}) {
  const { t } = useTranslation()
  const groups = byCandidate(results)

  return (
    <section className="flex max-w-3xl flex-col gap-6">
      <p
        role="status"
        className="flex min-h-5 items-center gap-2 text-sm text-muted-foreground"
      >
        {results.length > 0
          ? t("answers.search.results", {
              count: results.length,
              people: t("answers.search.people", { count: groups.length }),
            })
          : pending
            ? null
            : t("answers.search.empty", { query })}
        {pending ? (
          <span className="flex items-center gap-1.5 text-faint-foreground">
            <LoaderIcon
              aria-hidden="true"
              className="size-3.5 animate-spin motion-reduce:animate-none"
            />
            {t("answers.search.meaningPending")}
          </span>
        ) : null}
      </p>

      {groups.map((group) => (
        <section
          key={group[0].application}
          aria-labelledby={`candidate-${group[0].application}`}
          className="flex flex-col gap-1"
        >
          <h2
            id={`candidate-${group[0].application}`}
            className="flex items-baseline gap-2 px-3 text-base font-semibold"
          >
            {group[0].candidate}
            <span className="font-mono text-xs font-normal text-faint-foreground tabular-nums">
              {group.length}
            </span>
          </h2>
          <ol className="flex flex-col">
            {group.map((result) => (
              <li key={`${result.question.id}-${result.start}`}>
                <Moment jobId={jobId} query={query} result={result} />
              </li>
            ))}
          </ol>
        </section>
      ))}
    </section>
  )
}

function Moment({
  jobId,
  query,
  result,
}: {
  jobId: string
  query: string
  result: SearchResult
}) {
  const { t } = useTranslation()
  const target = new URLSearchParams({
    q: query,
    tab: "answers",
    at: String(result.at),
  })
  if (result.question.id !== null) {
    target.set("question", String(result.question.id))
  }
  const time = clockTime(result.at)

  return (
    <Link
      to={`/jobs/${jobId}/answers/${result.application}?${target}`}
      title={t("answers.search.open", { candidate: result.candidate, time })}
      className="group grid grid-cols-[3rem_1fr] gap-3 rounded-lg px-3 py-2.5 transition-colors hover:bg-foreground/[0.04] focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none"
    >
      <span className="pt-0.5 font-mono text-xs text-faint-foreground tabular-nums group-hover:text-foreground">
        {time}
      </span>
      <span className="flex min-w-0 flex-col gap-1">
        <span className="flex min-w-0 items-center gap-2 text-xs text-faint-foreground">
          <span className="shrink-0">
            {result.question.number
              ? t("answers.search.question", { n: result.question.number })
              : null}
          </span>
          <span className="truncate">{result.question.text}</span>
          {result.match === "meaning" ? (
            <span
              title={t("answers.search.byMeaningHint")}
              className="ml-auto flex shrink-0 items-center gap-1 rounded-sm border px-1.5 py-px text-[11px] text-muted-foreground"
            >
              <SparklesIcon aria-hidden="true" className="size-3" />
              {t("answers.search.byMeaning")}
            </span>
          ) : null}
        </span>
        <span className="text-sm/relaxed text-pretty">
          <Highlighted text={result.text} spans={result.highlights} />
        </span>
      </span>
    </Link>
  )
}
