import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import {
  ArrowRightIcon,
  CheckIcon,
  MailCheckIcon,
  MessageSquareTextIcon,
} from "lucide-react"
import { useState } from "react"
import { useTranslation } from "react-i18next"
import { Link, useParams } from "react-router"

import { ApiError, errorMessage } from "@/api/errors"
import {
  PORTAL_STEPS,
  portalQuery,
  renewLink,
  withdraw,
  type Portal,
  type PortalApplication,
} from "@/api/portal"
import { LanguageMenu } from "@/components/language-menu"
import { PortalDataRequests } from "@/components/portal-data-requests"
import { PortalInterview } from "@/components/portal-interview"
import { ThemeMenu } from "@/components/theme-menu"
import {
  AlertDialog,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog"
import { Button, buttonVariants } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import { useDocumentTitle } from "@/hooks/use-document-title"
import { shortDate } from "@/lib/format"
import { cn } from "@/lib/utils"

/**
 * Where someone who applied sees how each of their applications is going, from
 * the private link in their email. Their side of the process only: four plain
 * steps, what's waiting on them, and a respectful close when it ends.
 */
export function PortalPage() {
  const { t } = useTranslation()
  const { token = "" } = useParams()
  const portal = useQuery(portalQuery(token))
  useDocumentTitle(
    portal.data
      ? t("portal.title", { company: portal.data.company.name })
      : t("portal.titleShort")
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
          {portal.data ? (
            <span
              translate="no"
              className="truncate font-heading text-[17px] font-semibold tracking-[-0.02em]"
            >
              {portal.data.company.name}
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
        {portal.isPending ? (
          <div className="flex flex-col gap-4" aria-hidden="true">
            <Skeleton className="h-4 w-40" />
            <Skeleton className="h-8 w-2/3" />
            <Skeleton className="h-48 w-full" />
          </div>
        ) : portal.isError ? (
          <Unavailable token={token} error={portal.error} />
        ) : (
          <Applications token={token} data={portal.data} />
        )}
      </main>
    </div>
  )
}

function Unavailable({ token, error }: { token: string; error: Error }) {
  const { t } = useTranslation()
  const expired = error instanceof ApiError && error.status === 410
  const renew = useMutation({ mutationFn: () => renewLink(token) })

  return (
    <div className="flex flex-col items-start gap-4">
      <div role="alert" className="flex flex-col gap-2">
        <h1 className="text-2xl font-semibold tracking-[-0.025em] text-balance">
          {expired ? t("portal.expiredTitle") : t("portal.missingTitle")}
        </h1>
        <p className="text-pretty text-muted-foreground">
          {expired ? t("portal.expiredHint") : t("portal.missingHint")}
        </p>
      </div>
      {expired ? (
        renew.isSuccess ? (
          <p
            role="status"
            className="flex items-center gap-2 text-sm text-pretty"
          >
            <MailCheckIcon
              aria-hidden="true"
              className="size-4 shrink-0 text-success"
            />
            {t("portal.renewed")}
          </p>
        ) : (
          <>
            <Button disabled={renew.isPending} onClick={() => renew.mutate()}>
              {renew.isPending ? t("portal.renewing") : t("portal.renew")}
            </Button>
            {renew.isError ? (
              <p role="alert" className="text-sm text-destructive">
                {errorMessage(t, renew.error) || t("portal.renewFailed")}
              </p>
            ) : null}
          </>
        )
      ) : null}
    </div>
  )
}

function Applications({ token, data }: { token: string; data: Portal }) {
  const { t } = useTranslation()

  return (
    <div className="flex flex-col gap-10">
      <header className="flex flex-col gap-2">
        <p className="text-sm text-muted-foreground">
          {t("portal.eyebrow", { company: data.company.name })}
        </p>
        <h1 className="text-[28px] leading-tight font-semibold tracking-[-0.03em] text-balance">
          {t("portal.greeting", { name: data.first_name })}
        </h1>
        <p className="text-pretty text-muted-foreground">
          {t("portal.intro", { count: data.applications.length })}
        </p>
      </header>

      {data.applications.map((application) => (
        <ApplicationCard
          key={application.id}
          token={token}
          application={application}
        />
      ))}

      <PortalDataRequests token={token} />

      <footer className="flex flex-col gap-1 border-t pt-6 text-xs text-pretty text-faint-foreground">
        <p>{t("portal.private")}</p>
        <p>
          <Link
            to={`/careers/${data.company.slug}`}
            className="rounded-sm underline underline-offset-4 hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
          >
            {t("portal.otherJobs", { company: data.company.name })}
          </Link>
        </p>
      </footer>
    </div>
  )
}

function ApplicationCard({
  token,
  application,
}: {
  token: string
  application: PortalApplication
}) {
  const { t, i18n } = useTranslation()
  const titleId = `application-${application.id}`
  // Something waits on them: the marker goes to it, not to the step.
  const waiting =
    application.answers !== null ||
    application.interviews.some((interview) => interview.status === "awaiting")

  return (
    <article
      aria-labelledby={titleId}
      className="flex flex-col rounded-xl border bg-card"
    >
      <div className="flex flex-col gap-6 p-6">
        <h2
          id={titleId}
          lang={application.job.language}
          className="text-lg font-semibold tracking-[-0.02em] text-balance"
        >
          {application.job.title}
        </h2>
        <Steps application={application} quiet={waiting} />
        <Standing application={application} />
        {application.answers ? (
          <PendingAnswers answers={application.answers} />
        ) : null}
        {application.interviews.map((interview) => (
          <PortalInterview
            key={interview.id}
            token={token}
            interview={interview}
          />
        ))}
      </div>

      <footer className="flex min-h-12 flex-col items-start gap-1 border-t px-6 py-3 sm:flex-row sm:items-center sm:justify-between sm:py-2">
        <p className="text-xs text-faint-foreground">
          {t("portal.appliedOn", {
            date: shortDate(application.applied_at, i18n.language),
          })}
        </p>
        {application.can_withdraw ? (
          <WithdrawButton token={token} application={application} />
        ) : null}
      </footer>
    </article>
  )
}

/**
 * The four steps. The current one wears the marker (where you are) unless
 * something is waiting on them: then the marker is on that.
 */
function Steps({
  application,
  quiet,
}: {
  application: PortalApplication
  quiet: boolean
}) {
  const { t } = useTranslation()
  const current = PORTAL_STEPS.indexOf(application.step)

  return (
    <ol aria-label={t("portal.stepsLabel")} className="grid grid-cols-4 gap-2">
      {PORTAL_STEPS.map((step, index) => {
        const done = index < current
        const here = index === current
        return (
          <li
            key={step}
            aria-current={here ? "step" : undefined}
            className="flex flex-col gap-2"
          >
            <span
              aria-hidden="true"
              className={cn(
                "h-1 rounded-full transition-colors duration-300",
                done || here ? "bg-foreground/80" : "bg-foreground/10"
              )}
            />
            <span
              className={cn(
                "flex items-start gap-1 text-xs leading-tight",
                here
                  ? "font-medium text-foreground"
                  : done
                    ? "text-muted-foreground"
                    : "text-faint-foreground"
              )}
            >
              {done ? (
                <CheckIcon
                  aria-hidden="true"
                  className="mt-px size-3 shrink-0"
                />
              ) : null}
              <span className={cn(here && !quiet && "marker")}>
                {t(`portal.steps.${step}`)}
              </span>
              {done ? (
                <span className="sr-only">{t("portal.stepDone")}</span>
              ) : null}
            </span>
          </li>
        )
      })}
    </ol>
  )
}

/** What the step means for them, in words; and the close, when it ended. */
function Standing({ application }: { application: PortalApplication }) {
  const { t, i18n } = useTranslation()
  const since = application.since
    ? shortDate(application.since, i18n.language)
    : null

  if (application.closing) {
    return (
      <section
        aria-label={t("portal.closingLabel")}
        className="flex flex-col gap-3 rounded-lg border bg-background/40 p-5"
      >
        <p className="text-sm font-medium">{application.closing.subject}</p>
        <p
          lang={application.job.language}
          className="text-sm leading-relaxed text-pretty whitespace-pre-line text-foreground/90"
        >
          {application.closing.body}
        </p>
        <p className="text-xs text-faint-foreground">
          {shortDate(application.closing.sent_at, i18n.language)}
        </p>
      </section>
    )
  }

  const key = application.outcome ?? application.step
  return (
    <p aria-live="polite" className="text-sm text-pretty">
      {t(`portal.standing.${key}`, { date: since })}
      {since &&
      application.step !== "finished" &&
      application.step !== "received" ? (
        <span className="text-faint-foreground">
          {" "}
          {t("portal.since", { date: since })}
        </span>
      ) : null}
    </p>
  )
}

function PendingAnswers({
  answers,
}: {
  answers: NonNullable<PortalApplication["answers"]>
}) {
  const { t, i18n } = useTranslation()

  return (
    <div className="flex flex-col gap-4 rounded-lg border p-5 sm:flex-row sm:items-center sm:justify-between">
      <div className="flex items-start gap-3">
        <MessageSquareTextIcon
          aria-hidden="true"
          className="mt-0.5 size-4 shrink-0 text-muted-foreground"
        />
        <div className="flex flex-col gap-1">
          <p className="text-sm font-medium">{t("portal.answersTitle")}</p>
          <p className="text-xs text-pretty text-muted-foreground">
            {t("portal.answersHint", {
              date: shortDate(answers.expires_at, i18n.language),
            })}
          </p>
        </div>
      </div>
      <Link
        to={`/answers/${answers.token}`}
        className={cn(buttonVariants({ size: "sm" }), "shrink-0 self-start")}
      >
        {answers.status === "started"
          ? t("portal.answersContinue")
          : t("portal.answersStart")}
        <ArrowRightIcon data-icon="inline-end" aria-hidden="true" />
      </Link>
    </div>
  )
}

function WithdrawButton({
  token,
  application,
}: {
  token: string
  application: PortalApplication
}) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const [open, setOpen] = useState(false)
  const leave = useMutation({
    mutationFn: () => withdraw(token, application.id),
    onSuccess: (next) => {
      queryClient.setQueryData(portalQuery(token).queryKey, next)
      setOpen(false)
    },
  })

  return (
    <>
      <Button
        variant="ghost"
        size="sm"
        className="-ml-2.5 text-muted-foreground hover:text-destructive sm:-mr-2.5 sm:ml-0"
        onClick={() => setOpen(true)}
      >
        {t("portal.withdraw")}
      </Button>
      <AlertDialog open={open} onOpenChange={setOpen}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>
              {t("portal.withdrawTitle", { job: application.job.title })}
            </AlertDialogTitle>
            <AlertDialogDescription>
              {t("portal.withdrawDescription")}
            </AlertDialogDescription>
          </AlertDialogHeader>
          {leave.isError ? (
            <p role="alert" className="text-sm text-destructive">
              {errorMessage(t, leave.error) || t("portal.withdrawFailed")}
            </p>
          ) : null}
          <AlertDialogFooter>
            <AlertDialogCancel>{t("portal.keep")}</AlertDialogCancel>
            <Button
              variant="destructive"
              disabled={leave.isPending}
              onClick={() => leave.mutate()}
            >
              {leave.isPending
                ? t("portal.withdrawing")
                : t("portal.withdrawConfirm")}
            </Button>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  )
}
