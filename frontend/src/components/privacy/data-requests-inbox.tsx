import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { DownloadIcon, LockIcon, TriangleAlertIcon } from "lucide-react"
import { useId, useState, type ReactNode } from "react"
import { useTranslation } from "react-i18next"

import {
  inboxQuery,
  rejectRequest,
  resolveRequest,
  startRequest,
  type InboxRequest,
} from "@/api/data-requests"
import { errorMessage } from "@/api/errors"
import { useSession } from "@/auth/session"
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
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Textarea } from "@/components/ui/textarea"
import { shortDate } from "@/lib/format"
import { cn } from "@/lib/utils"

// What a rectification can correct on the person's record.
const RECTIFIABLE = ["full_name", "email", "phone"] as const

// Days before the deadline when a request turns urgent, as the alert does.
const URGENT_DAYS = 5

/** The deadline in words, urgent when it's close or past. */
function Due({ item }: { item: InboxRequest }) {
  const { t, i18n } = useTranslation()
  if (!item.due_on) return null
  if (item.days_left === null || item.days_left === undefined) {
    return (
      <span className="text-xs text-faint-foreground">
        {t(`dataRequests.status.${item.status}`)}
      </span>
    )
  }
  const late = item.days_left < 0
  return (
    <span
      className={cn(
        "flex items-center gap-1 text-xs tabular-nums",
        item.days_left <= URGENT_DAYS
          ? "text-destructive"
          : "text-muted-foreground"
      )}
    >
      {item.days_left <= URGENT_DAYS ? (
        <TriangleAlertIcon aria-hidden="true" className="size-3.5" />
      ) : null}
      {late
        ? t("dataRequests.inbox.overdue", { count: -item.days_left })
        : t("dataRequests.inbox.dueIn", {
            count: item.days_left,
            date: shortDate(item.due_on, i18n.language),
          })}
    </span>
  )
}

/**
 * Requests people made about their data, soonest deadline first. Each shows
 * both laws' deadlines, and is answered here, on the record.
 */
export function DataRequestsInbox() {
  const { t } = useTranslation()
  const { session } = useSession()
  const inbox = useQuery({
    ...inboxQuery(session?.company.id ?? ""),
    // A worker is making an export or erasing someone: follow it until it's done.
    refetchInterval: (query) =>
      query.state.data?.some(
        (item) =>
          item.status === "in_progress" &&
          (item.kind === "access" || item.kind === "cancellation") &&
          item.resolved_by_name
      )
        ? 2000
        : false,
  })
  const [open, setOpen] = useState<number | null>(null)
  const id = useId()
  const current = inbox.data?.find((item) => item.id === open) ?? null
  const pending = inbox.data?.filter(
    (item) => item.status === "received" || item.status === "in_progress"
  ).length

  return (
    <section aria-labelledby={id} className="flex flex-col gap-4">
      <div className="flex flex-col gap-1">
        <h2 id={id} className="font-sans text-base font-semibold">
          {t("dataRequests.inbox.title")}
          {pending ? (
            <span className="ml-2 font-mono text-xs font-normal text-faint-foreground tabular-nums">
              {t("dataRequests.inbox.open", { count: pending })}
            </span>
          ) : null}
        </h2>
        <p className="max-w-2xl text-sm text-pretty text-muted-foreground">
          {t("dataRequests.inbox.note")}
        </p>
      </div>
      {inbox.isError ? (
        <p role="alert" className="text-sm text-destructive">
          {errorMessage(t, inbox.error)}
        </p>
      ) : inbox.data && inbox.data.length === 0 ? (
        <p className="rounded-xl border border-dashed px-5 py-6 text-sm text-pretty text-muted-foreground">
          {t("dataRequests.inbox.none")}
        </p>
      ) : (
        <ul className="flex flex-col divide-y rounded-xl border bg-card">
          {inbox.data?.map((item) => (
            <li
              key={item.id}
              className="flex flex-wrap items-center justify-between gap-x-6 gap-y-2 px-4 py-3"
            >
              <div className="flex min-w-0 flex-col gap-0.5">
                <span className="text-sm font-medium">
                  {t(`dataRequests.kinds.${item.kind}`)}
                  <span className="ml-2 font-mono text-xs font-normal text-faint-foreground">
                    {item.reference}
                  </span>
                </span>
                <span className="truncate text-xs text-muted-foreground">
                  {t("dataRequests.inbox.who", {
                    name: item.person
                      ? item.person.full_name
                      : t("dataRequests.inbox.erased"),
                    status: t(`dataRequests.status.${item.status}`),
                  })}
                </span>
                <Due item={item} />
              </div>
              <Button
                variant="outline"
                size="sm"
                onClick={() => setOpen(item.id)}
              >
                {item.status === "received" || item.status === "in_progress"
                  ? t("dataRequests.inbox.answer")
                  : t("dataRequests.inbox.view")}
              </Button>
            </li>
          ))}
        </ul>
      )}
      {current ? (
        <RequestDialog item={current} onClose={() => setOpen(null)} />
      ) : null}
    </section>
  )
}

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-0.5">
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className="text-sm">{children}</dd>
    </div>
  )
}

function RequestDialog({
  item,
  onClose,
}: {
  item: InboxRequest
  onClose: () => void
}) {
  const { t, i18n } = useTranslation()
  const { session } = useSession()
  const queryClient = useQueryClient()
  const ids = { note: useId(), reason: useId(), fields: useId() }
  const [note, setNote] = useState("")
  const [reason, setReason] = useState("")
  const [changes, setChanges] = useState({
    full_name: item.person?.full_name ?? "",
    email: item.person?.email ?? "",
    phone: item.person?.phone ?? "",
  })
  const [erasing, setErasing] = useState(false)
  const refresh = () =>
    queryClient.invalidateQueries({
      queryKey: ["data-requests", session?.company.id ?? ""],
    })
  const act = useMutation({
    mutationFn: (action: "start" | "resolve" | "reject") => {
      if (action === "start") return startRequest(item.id)
      if (action === "reject") return rejectRequest(item.id, reason.trim())
      const edited = Object.fromEntries(
        Object.entries(changes).filter(
          ([key, value]) =>
            value.trim() !==
            ((item.person?.[key as keyof typeof changes] as string) ?? "")
        )
      )
      return resolveRequest(item.id, {
        note: note.trim(),
        ...(item.kind === "rectification" ? { changes: edited } : {}),
      })
    },
    onSuccess: () => {
      setErasing(false)
      void refresh()
    },
  })
  const open = item.status === "received" || item.status === "in_progress"
  const working =
    item.status === "in_progress" &&
    (item.kind === "access" || item.kind === "cancellation") &&
    Boolean(item.resolved_by_name)
  const held = item.person?.applications.some(
    (application) => application.hold_reason
  )
  const date = (value: string | null | undefined) =>
    value ? shortDate(value, i18n.language) : "—"

  return (
    <Dialog open onOpenChange={(next) => !next && onClose()}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto overscroll-contain sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>
            {t("dataRequests.inbox.titleOf", {
              kind: t(`dataRequests.kinds.${item.kind}`),
              reference: item.reference,
            })}
          </DialogTitle>
          <DialogDescription>
            {t(`dataRequests.hints.${item.kind}`)}
          </DialogDescription>
        </DialogHeader>

        <dl className="grid gap-x-6 gap-y-3 sm:grid-cols-2">
          <Field label={t("dataRequests.inbox.person")}>
            {item.person ? (
              <span className="flex flex-col">
                <span className="font-medium">{item.person.full_name}</span>
                <span className="text-muted-foreground">
                  {item.person.email}
                </span>
              </span>
            ) : (
              <span className="text-muted-foreground">
                {t("dataRequests.inbox.erased")}
              </span>
            )}
          </Field>
          <Field label={t("dataRequests.inbox.statusLabel")}>
            {t(`dataRequests.status.${item.status}`)}
          </Field>
          <Field label={t("dataRequests.inbox.lfpdppp")}>
            {date(item.lfpdppp_due)}
          </Field>
          <Field label={t("dataRequests.inbox.gdpr")}>
            {date(item.gdpr_due)}
          </Field>
        </dl>
        {item.details ? (
          <blockquote className="border-l-2 border-primary-edge pl-3 text-sm whitespace-pre-line text-muted-foreground">
            {item.details}
          </blockquote>
        ) : null}
        {item.person?.applications.length ? (
          <ul className="flex flex-col gap-1 text-sm">
            {item.person.applications.map((application) => (
              <li key={application.id} className="flex items-center gap-2">
                {application.hold_reason ? (
                  <LockIcon aria-hidden="true" className="size-3.5 shrink-0" />
                ) : null}
                <span>{application.job_title}</span>
                <span className="text-xs text-faint-foreground">
                  {t(`stages.${application.stage_kind as "applied"}`)}
                </span>
              </li>
            ))}
          </ul>
        ) : null}

        {!open ? (
          <div className="flex flex-col gap-2 border-t pt-4 text-sm">
            <p>
              {t("dataRequests.inbox.closedBy", {
                name: item.resolved_by_name || "—",
                date: date(item.resolved_at),
              })}
            </p>
            {item.resolution ? (
              <p className="text-pretty text-muted-foreground">
                {item.resolution}
              </p>
            ) : null}
            {item.export_url ? (
              <a
                href={item.export_url}
                className="inline-flex w-fit items-center gap-1.5 rounded-sm font-medium underline-offset-4 hover:underline focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
              >
                <DownloadIcon aria-hidden="true" className="size-4" />
                {t("dataRequests.inbox.download")}
              </a>
            ) : null}
          </div>
        ) : working ? (
          <p
            role="status"
            className="border-t pt-4 text-sm text-muted-foreground"
          >
            {item.kind === "access"
              ? t("dataRequests.inbox.exporting")
              : t("dataRequests.inbox.erasing")}
          </p>
        ) : (
          <div className="flex flex-col gap-4 border-t pt-4">
            {item.status === "received" ? (
              <div>
                <Button
                  variant="outline"
                  size="sm"
                  disabled={act.isPending}
                  onClick={() => act.mutate("start")}
                >
                  {t("dataRequests.inbox.start")}
                </Button>
              </div>
            ) : null}
            {item.kind === "rectification" ? (
              <div className="grid gap-3 sm:grid-cols-3">
                {RECTIFIABLE.map((key) => (
                  <div key={key} className="flex flex-col gap-1.5">
                    <label
                      htmlFor={`${ids.fields}-${key}`}
                      className="text-xs font-medium"
                    >
                      {t(`dataRequests.inbox.fields.${key}`)}
                    </label>
                    <Input
                      id={`${ids.fields}-${key}`}
                      name={key}
                      autoComplete="off"
                      type={
                        key === "email"
                          ? "email"
                          : key === "phone"
                            ? "tel"
                            : "text"
                      }
                      spellCheck={key === "full_name"}
                      value={changes[key]}
                      onChange={(event) =>
                        setChanges((current) => ({
                          ...current,
                          [key]: event.target.value,
                        }))
                      }
                    />
                  </div>
                ))}
              </div>
            ) : null}
            <div className="flex flex-col gap-1.5">
              <label htmlFor={ids.note} className="text-sm font-medium">
                {t("dataRequests.inbox.answerLabel")}
              </label>
              <Textarea
                id={ids.note}
                name="note"
                autoComplete="off"
                rows={2}
                maxLength={2000}
                value={note}
                placeholder={t("dataRequests.inbox.notePlaceholder")}
                onChange={(event) => setNote(event.target.value)}
              />
            </div>
            {held && item.kind === "cancellation" ? (
              <p className="flex items-start gap-2 text-sm text-pretty text-destructive">
                <LockIcon
                  aria-hidden="true"
                  className="mt-0.5 size-4 shrink-0"
                />
                {t("dataRequests.inbox.held")}
              </p>
            ) : null}
            <div className="flex flex-wrap gap-2">
              {item.kind === "cancellation" ? (
                <Button
                  variant="destructive"
                  disabled={act.isPending || held}
                  onClick={() => setErasing(true)}
                >
                  {t("dataRequests.inbox.erase")}
                </Button>
              ) : (
                <Button
                  disabled={act.isPending}
                  onClick={() => act.mutate("resolve")}
                >
                  {t(`dataRequests.inbox.resolve.${item.kind}`)}
                </Button>
              )}
            </div>
            <div className="flex flex-col gap-1.5 border-t pt-4">
              <label htmlFor={ids.reason} className="text-sm font-medium">
                {t("dataRequests.inbox.rejectReason")}
              </label>
              <Textarea
                id={ids.reason}
                name="reason"
                autoComplete="off"
                rows={2}
                maxLength={2000}
                value={reason}
                placeholder={t("dataRequests.inbox.rejectPlaceholder")}
                onChange={(event) => setReason(event.target.value)}
              />
              <div>
                <Button
                  variant="outline"
                  size="sm"
                  disabled={act.isPending || !reason.trim()}
                  onClick={() => act.mutate("reject")}
                >
                  {t("dataRequests.inbox.reject")}
                </Button>
              </div>
            </div>
            {act.isError ? (
              <p role="alert" className="text-sm text-destructive">
                {errorMessage(t, act.error)}
              </p>
            ) : null}
          </div>
        )}
        <AlertDialog open={erasing} onOpenChange={setErasing}>
          <AlertDialogContent>
            <AlertDialogHeader>
              <AlertDialogTitle>
                {t("dataRequests.inbox.eraseTitle", {
                  name: item.person?.full_name ?? "",
                })}
              </AlertDialogTitle>
              <AlertDialogDescription>
                {t("dataRequests.inbox.eraseBody")}
              </AlertDialogDescription>
            </AlertDialogHeader>
            <AlertDialogFooter>
              <AlertDialogCancel>
                {t("dataRequests.inbox.keep")}
              </AlertDialogCancel>
              <Button
                variant="destructive"
                disabled={act.isPending}
                onClick={() => act.mutate("resolve")}
              >
                {t("dataRequests.inbox.eraseConfirm")}
              </Button>
            </AlertDialogFooter>
          </AlertDialogContent>
        </AlertDialog>
      </DialogContent>
    </Dialog>
  )
}
