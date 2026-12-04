import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { ExternalLinkIcon, LockIcon, ShieldCheckIcon } from "lucide-react"
import { useId, useState, type FormEvent, type ReactNode } from "react"
import { useTranslation } from "react-i18next"
import { Link } from "react-router"

import { currentCompanyQuery } from "@/api/careers"
import { errorMessage } from "@/api/errors"
import {
  privacyQuery,
  publishNotice,
  releaseHold,
  savePolicy,
  type Policy,
  type PrivacySettings,
  type Retained,
} from "@/api/privacy"
import { useRole } from "@/auth/roles"
import { useSession } from "@/auth/session"
import { DataRequestsInbox } from "@/components/privacy/data-requests-inbox"
import { HoldDialog } from "@/components/privacy/hold-dialog"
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
import { Input } from "@/components/ui/input"
import { Skeleton } from "@/components/ui/skeleton"
import { Textarea } from "@/components/ui/textarea"
import { useDocumentTitle } from "@/hooks/use-document-title"
import { relativeTime, shortDate } from "@/lib/format"

/**
 * Candidates' data is kept only while it's needed (LFPDPPP, GDPR): how long, what
 * the next purge takes, what's kept for a legal reason, and the notice candidates
 * accept. Admins only.
 */
export function PrivacyPage() {
  const { t } = useTranslation()
  const { session } = useSession()
  const { isAdmin } = useRole()
  const companyId = session?.company.id ?? ""
  const data = useQuery({ ...privacyQuery(companyId), enabled: isAdmin })
  useDocumentTitle(t("privacy.title"))

  if (!isAdmin) {
    return (
      <p className="text-sm text-muted-foreground">{t("privacy.adminOnly")}</p>
    )
  }
  return (
    <div className="flex max-w-4xl flex-col gap-10">
      <header className="flex flex-col gap-2">
        <h1 className="text-[28px] leading-tight font-semibold tracking-[-0.03em]">
          {t("privacy.title")}
        </h1>
        <p className="max-w-2xl text-pretty text-muted-foreground">
          {t("privacy.description")}
        </p>
      </header>
      {data.isPending ? (
        <div className="flex flex-col gap-6" aria-hidden="true">
          <Skeleton className="h-40" />
          <Skeleton className="h-56" />
        </div>
      ) : data.isError ? (
        <p role="alert" className="text-sm text-destructive">
          {errorMessage(t, data.error)}
        </p>
      ) : (
        <>
          <DataRequestsInbox />
          <PolicyForm key={JSON.stringify(data.data.policy)} data={data.data} />
          <Upcoming data={data.data} />
          <Held data={data.data} />
          <Purged data={data.data} />
          <NoticeEditor data={data.data} />
        </>
      )}
    </div>
  )
}

function Section({
  title,
  note,
  children,
  action,
}: {
  title: string
  note?: string
  children: ReactNode
  action?: ReactNode
}) {
  const id = useId()
  return (
    <section aria-labelledby={id} className="flex flex-col gap-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="flex min-w-0 flex-col gap-1">
          <h2 id={id} className="font-sans text-base font-semibold">
            {title}
          </h2>
          {note ? (
            <p className="max-w-2xl text-sm text-pretty text-muted-foreground">
              {note}
            </p>
          ) : null}
        </div>
        {action}
      </div>
      {children}
    </section>
  )
}

function useRefresh() {
  const { session } = useSession()
  const queryClient = useQueryClient()
  return () =>
    queryClient.invalidateQueries({
      queryKey: ["privacy", session?.company.id ?? ""],
    })
}

const FIELDS = [
  { key: "closed_months", min: 1, max: 120 },
  { key: "hired_months", min: 0, max: 240 },
  { key: "notice_days", min: 1, max: 60 },
] as const

function PolicyForm({ data }: { data: PrivacySettings }) {
  const { t } = useTranslation()
  const { session } = useSession()
  const queryClient = useQueryClient()
  const ids = {
    closed_months: useId(),
    hired_months: useId(),
    notice_days: useId(),
  }
  const [values, setValues] = useState<Record<keyof Policy, string>>({
    closed_months: String(data.policy.closed_months),
    hired_months: String(data.policy.hired_months),
    notice_days: String(data.policy.notice_days),
  })
  const save = useMutation({
    mutationFn: () =>
      savePolicy({
        closed_months: Number(values.closed_months),
        hired_months: Number(values.hired_months),
        notice_days: Number(values.notice_days),
      }),
    onSuccess: (next) =>
      queryClient.setQueryData(
        privacyQuery(session?.company.id ?? "").queryKey,
        next
      ),
  })
  const submit = (event: FormEvent) => {
    event.preventDefault()
    save.mutate()
  }
  return (
    <Section title={t("privacy.policy.title")} note={t("privacy.policy.note")}>
      <form
        onSubmit={submit}
        className="flex flex-col gap-4 rounded-xl border bg-card p-5"
      >
        <div className="grid gap-4 sm:grid-cols-3">
          {FIELDS.map((field) => (
            <div key={field.key} className="flex flex-col gap-1.5">
              <label htmlFor={ids[field.key]} className="text-sm font-medium">
                {t(`privacy.policy.${field.key}`)}
              </label>
              <Input
                id={ids[field.key]}
                name={field.key}
                type="number"
                inputMode="numeric"
                autoComplete="off"
                min={field.min}
                max={field.max}
                required
                value={values[field.key]}
                onChange={(event) =>
                  setValues((current) => ({
                    ...current,
                    [field.key]: event.target.value,
                  }))
                }
                className="w-28 tabular-nums"
              />
              <p className="text-xs text-pretty text-faint-foreground">
                {t(`privacy.policy.${field.key}Hint`)}
              </p>
            </div>
          ))}
        </div>
        <div className="flex flex-wrap items-center gap-3 border-t pt-4">
          <Button type="submit" size="sm" disabled={save.isPending}>
            {save.isPending ? t("privacy.saving") : t("privacy.policy.save")}
          </Button>
          <p role="status" className="text-xs text-muted-foreground">
            {save.isError
              ? errorMessage(t, save.error)
              : save.isSuccess
                ? t("privacy.policy.saved")
                : t("privacy.policy.announced", {
                    count: data.policy.notice_days,
                  })}
          </p>
        </div>
      </form>
    </Section>
  )
}

function Row({
  item,
  action,
  children,
}: {
  item: Retained
  action: ReactNode
  children: ReactNode
}) {
  const { t } = useTranslation()
  return (
    <li className="flex flex-wrap items-center justify-between gap-x-6 gap-y-2 px-4 py-3">
      <div className="flex min-w-0 flex-col gap-0.5">
        <Link
          to={`/jobs/${item.job_id}/candidates/${item.application}`}
          className="w-fit max-w-full rounded-sm text-sm font-medium break-words underline-offset-4 hover:underline focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
        >
          {item.candidate}
        </Link>
        <span className="text-xs text-muted-foreground">
          {item.job_title}
          {" · "}
          {t(`privacy.outcome.${item.outcome as "hired" | "closed"}`)}
        </span>
        {children}
      </div>
      {action}
    </li>
  )
}

function Upcoming({ data }: { data: PrivacySettings }) {
  const { t, i18n } = useTranslation()
  const refresh = useRefresh()
  const [holding, setHolding] = useState<Retained | null>(null)
  return (
    <Section
      title={t("privacy.upcoming.title")}
      note={t("privacy.upcoming.note", { count: data.policy.notice_days })}
    >
      {data.upcoming.length === 0 ? (
        <p className="rounded-xl border border-dashed px-5 py-6 text-sm text-pretty text-muted-foreground">
          {t("privacy.upcoming.none", { count: data.policy.notice_days })}
        </p>
      ) : (
        <ul className="flex flex-col divide-y rounded-xl border bg-card">
          {data.upcoming.map((item) => (
            <Row
              key={item.application}
              item={item}
              action={
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => setHolding(item)}
                  aria-label={t("privacy.hold.action", {
                    name: item.candidate,
                  })}
                >
                  <LockIcon data-icon="inline-start" aria-hidden="true" />
                  {t("privacy.hold.short")}
                </Button>
              }
            >
              <span className="text-xs text-faint-foreground tabular-nums">
                {item.purge_on
                  ? t("privacy.upcoming.on", {
                      date: shortDate(item.purge_on, i18n.language),
                      closed: shortDate(item.closed_at, i18n.language),
                    })
                  : null}
              </span>
            </Row>
          ))}
        </ul>
      )}
      {holding ? (
        <HoldDialog
          applicationId={holding.application}
          name={holding.candidate}
          open
          onOpenChange={(open) => {
            if (!open) setHolding(null)
          }}
          onDone={() => void refresh()}
        />
      ) : null}
    </Section>
  )
}

function Held({ data }: { data: PrivacySettings }) {
  const { t, i18n } = useTranslation()
  const refresh = useRefresh()
  const release = useMutation({
    mutationFn: (application: number) => releaseHold(application),
    onSuccess: () => void refresh(),
  })
  if (data.held.length === 0) return null
  return (
    <Section title={t("privacy.held.title")} note={t("privacy.held.note")}>
      <ul className="flex flex-col divide-y rounded-xl border bg-card">
        {data.held.map((item) => (
          <Row
            key={item.application}
            item={item}
            action={
              <Button
                variant="ghost"
                size="sm"
                disabled={release.isPending}
                onClick={() => release.mutate(item.application)}
                aria-label={t("privacy.held.releaseFor", {
                  name: item.candidate,
                })}
              >
                {t("privacy.held.release")}
              </Button>
            }
          >
            <q className="text-xs text-pretty text-muted-foreground">
              {item.hold_reason}
            </q>
            <span className="text-xs text-faint-foreground">
              {t("privacy.held.by", {
                name: item.held_by_name,
                time: item.held_at
                  ? relativeTime(item.held_at, i18n.language)
                  : "",
              })}
            </span>
          </Row>
        ))}
      </ul>
      {release.isError ? (
        <p role="alert" className="text-sm text-destructive">
          {errorMessage(t, release.error)}
        </p>
      ) : null}
    </Section>
  )
}

function Purged({ data }: { data: PrivacySettings }) {
  const { t, i18n } = useTranslation()
  return (
    <Section title={t("privacy.purged.title")} note={t("privacy.purged.note")}>
      {data.purged.length === 0 ? (
        <p className="text-sm text-faint-foreground">
          {t("privacy.purged.none")}
        </p>
      ) : (
        <ul className="flex flex-col gap-1.5">
          {data.purged.map((day) => (
            <li
              key={day.day}
              className="flex items-baseline gap-3 text-sm tabular-nums"
            >
              <span className="w-28 text-muted-foreground">
                {shortDate(day.day, i18n.language)}
              </span>
              <span>{t("privacy.purged.count", { count: day.count })}</span>
            </li>
          ))}
        </ul>
      )}
    </Section>
  )
}

function NoticeEditor({ data }: { data: PrivacySettings }) {
  const { t, i18n } = useTranslation()
  const { session } = useSession()
  const refresh = useRefresh()
  const company = useQuery(currentCompanyQuery(session?.company.id ?? ""))
  const ids = { es: useId(), en: useId(), error: useId() }
  const notice = data.notice
  const [bodyEs, setBodyEs] = useState(notice.body_es)
  const [bodyEn, setBodyEn] = useState(notice.body_en)
  const [confirming, setConfirming] = useState(false)
  const [missing, setMissing] = useState(false)
  const publish = useMutation({
    mutationFn: () => publishNotice({ body_es: bodyEs, body_en: bodyEn }),
    onSuccess: () => {
      setConfirming(false)
      void refresh()
    },
  })
  const next = notice.custom ? `v${Number(notice.version.slice(1)) + 1}` : "v1"
  return (
    <Section
      title={t("privacy.notice.title")}
      note={
        notice.custom
          ? t("privacy.notice.current", {
              version: notice.version,
              name: notice.published_by_name,
              date: notice.published_at
                ? shortDate(notice.published_at, i18n.language)
                : "",
            })
          : t("privacy.notice.default")
      }
      action={
        company.data ? (
          <Link
            to={`/careers/${company.data.slug}/privacy`}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1.5 rounded-sm text-sm font-medium underline-offset-4 hover:underline focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
          >
            {t("privacy.notice.view")}
            <ExternalLinkIcon aria-hidden="true" className="size-3.5" />
          </Link>
        ) : null
      }
    >
      <form
        onSubmit={(event) => {
          event.preventDefault()
          if (!bodyEs.trim()) {
            setMissing(true)
            document.getElementById(ids.es)?.focus()
            return
          }
          setConfirming(true)
        }}
        className="flex flex-col gap-4 rounded-xl border bg-card p-5"
      >
        <div className="flex flex-col gap-1.5">
          <label htmlFor={ids.es} className="text-sm font-medium">
            {t("privacy.notice.es")}
          </label>
          <Textarea
            id={ids.es}
            name="body_es"
            lang="es"
            autoComplete="off"
            rows={10}
            maxLength={20000}
            value={bodyEs}
            placeholder={t("privacy.notice.placeholder")}
            aria-invalid={missing || undefined}
            aria-describedby={missing ? ids.error : undefined}
            onChange={(event) => {
              setBodyEs(event.target.value)
              setMissing(false)
            }}
            className="font-mono text-xs leading-relaxed"
          />
          {missing ? (
            <p id={ids.error} role="alert" className="text-sm text-destructive">
              {t("privacy.notice.required")}
            </p>
          ) : null}
        </div>
        <div className="flex flex-col gap-1.5">
          <label htmlFor={ids.en} className="text-sm font-medium">
            {t("privacy.notice.en")}
          </label>
          <Textarea
            id={ids.en}
            name="body_en"
            lang="en"
            autoComplete="off"
            rows={6}
            maxLength={20000}
            value={bodyEn}
            onChange={(event) => setBodyEn(event.target.value)}
            className="font-mono text-xs leading-relaxed"
          />
        </div>
        <div className="flex flex-wrap items-center gap-3 border-t pt-4">
          <Button type="submit" size="sm">
            <ShieldCheckIcon data-icon="inline-start" aria-hidden="true" />
            {t("privacy.notice.publish", { version: next })}
          </Button>
          <p className="text-xs text-pretty text-faint-foreground">
            {t("privacy.notice.hint")}
          </p>
        </div>
      </form>
      <AlertDialog open={confirming} onOpenChange={setConfirming}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>
              {t("privacy.notice.confirmTitle", { version: next })}
            </AlertDialogTitle>
            <AlertDialogDescription>
              {t("privacy.notice.confirmBody")}
            </AlertDialogDescription>
          </AlertDialogHeader>
          {publish.isError ? (
            <p role="alert" className="text-sm text-destructive">
              {errorMessage(t, publish.error)}
            </p>
          ) : null}
          <AlertDialogFooter>
            <AlertDialogCancel>{t("privacy.notice.cancel")}</AlertDialogCancel>
            <Button
              disabled={publish.isPending}
              onClick={() => publish.mutate()}
            >
              {publish.isPending
                ? t("privacy.notice.publishing")
                : t("privacy.notice.confirm", { version: next })}
            </Button>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </Section>
  )
}
