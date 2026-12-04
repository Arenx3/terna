import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { DownloadIcon, MailCheckIcon } from "lucide-react"
import { useId, useState, type FormEvent } from "react"
import { useTranslation } from "react-i18next"

import {
  askForData,
  portalRequestsQuery,
  REQUEST_KINDS,
  type DataRequestKind,
  type PortalRequest,
} from "@/api/data-requests"
import { errorMessage } from "@/api/errors"
import { Button } from "@/components/ui/button"
import { Textarea } from "@/components/ui/textarea"
import { shortDate } from "@/lib/format"
import { cn } from "@/lib/utils"

/**
 * The person's rights over their data (ARCO under Mexican law, the GDPR's in
 * Europe), from their portal: ask, confirm from the email, follow the answer.
 */
export function PortalDataRequests({ token }: { token: string }) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const query = portalRequestsQuery(token)
  const requests = useQuery(query)
  const ids = { details: useId(), heading: useId() }
  const [kind, setKind] = useState<DataRequestKind | null>(null)
  const [details, setDetails] = useState("")
  const [missing, setMissing] = useState(false)
  const ask = useMutation({
    mutationFn: () =>
      askForData(token, {
        kind: kind as DataRequestKind,
        details: details.trim(),
      }),
    onSuccess: () => {
      setKind(null)
      setDetails("")
      void queryClient.invalidateQueries({ queryKey: query.queryKey })
    },
  })
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!kind) {
      setMissing(true)
      event.currentTarget.querySelector<HTMLInputElement>("input")?.focus()
      return
    }
    ask.mutate()
  }

  return (
    <section aria-labelledby={ids.heading} className="flex flex-col gap-4">
      <div className="flex flex-col gap-1">
        <h2
          id={ids.heading}
          className="text-lg font-semibold tracking-[-0.01em]"
        >
          {t("dataRequests.portal.title")}
        </h2>
        <p className="text-sm text-pretty text-muted-foreground">
          {t("dataRequests.portal.intro")}
        </p>
      </div>

      {requests.data?.length ? (
        <ul className="flex flex-col divide-y rounded-xl border">
          {requests.data.map((item) => (
            <RequestItem key={item.reference} item={item} />
          ))}
        </ul>
      ) : null}

      {ask.isSuccess ? (
        <p
          role="status"
          className="flex items-start gap-2 rounded-xl border border-primary-edge/60 bg-card px-4 py-3 text-sm text-pretty"
        >
          <MailCheckIcon
            aria-hidden="true"
            className="mt-0.5 size-4 shrink-0"
          />
          {t("dataRequests.portal.sent", { reference: ask.data.reference })}
        </p>
      ) : null}

      <form
        onSubmit={submit}
        className="flex flex-col gap-4 rounded-xl border p-5"
      >
        <fieldset className="flex flex-col gap-2">
          <legend className="mb-2 text-sm font-medium">
            {t("dataRequests.portal.which")}
          </legend>
          {REQUEST_KINDS.map((option) => (
            <label
              key={option}
              className={cn(
                "flex cursor-pointer items-start gap-3 rounded-lg border px-3 py-2.5 transition-colors has-checked:border-primary-edge has-checked:bg-secondary has-focus-visible:ring-2 has-focus-visible:ring-ring"
              )}
            >
              <input
                type="radio"
                name="kind"
                value={option}
                checked={kind === option}
                onChange={() => {
                  setKind(option)
                  setMissing(false)
                }}
                className="mt-1 size-4 accent-primary"
              />
              <span className="flex flex-col gap-0.5">
                <span className="text-sm font-medium">
                  {t(`dataRequests.kinds.${option}`)}
                </span>
                <span className="text-xs text-pretty text-muted-foreground">
                  {t(`dataRequests.hints.${option}`)}
                </span>
              </span>
            </label>
          ))}
          {missing ? (
            <p role="alert" className="text-sm text-destructive">
              {t("dataRequests.portal.pick")}
            </p>
          ) : null}
        </fieldset>
        <div className="flex flex-col gap-1.5">
          <label htmlFor={ids.details} className="text-sm font-medium">
            {t("dataRequests.portal.details")}
          </label>
          <Textarea
            id={ids.details}
            name="details"
            autoComplete="off"
            rows={3}
            maxLength={2000}
            value={details}
            placeholder={t("dataRequests.portal.detailsPlaceholder")}
            onChange={(event) => setDetails(event.target.value)}
          />
        </div>
        {ask.isError ? (
          <p role="alert" className="text-sm text-destructive">
            {errorMessage(t, ask.error)}
          </p>
        ) : null}
        <div className="flex flex-wrap items-center gap-3">
          <Button type="submit" disabled={ask.isPending}>
            {ask.isPending
              ? t("dataRequests.portal.sending")
              : t("dataRequests.portal.send")}
          </Button>
          <p className="text-xs text-pretty text-faint-foreground">
            {t("dataRequests.portal.confirmHint")}
          </p>
        </div>
      </form>
    </section>
  )
}

function RequestItem({ item }: { item: PortalRequest }) {
  const { t, i18n } = useTranslation()
  return (
    <li className="flex flex-col gap-1 px-4 py-3">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <span className="text-sm font-medium">
          {t(`dataRequests.kinds.${item.kind}`)}
          <span className="ml-2 font-mono text-xs font-normal text-faint-foreground">
            {item.reference}
          </span>
        </span>
        <span className="text-xs text-muted-foreground">
          {t(`dataRequests.status.${item.status}`)}
        </span>
      </div>
      {item.due_on &&
      (item.status === "received" || item.status === "in_progress") ? (
        <span className="text-xs text-faint-foreground">
          {t("dataRequests.portal.dueOn", {
            date: shortDate(item.due_on, i18n.language),
          })}
        </span>
      ) : null}
      {item.resolution ? (
        <p className="text-sm text-pretty text-muted-foreground">
          {item.resolution}
        </p>
      ) : null}
      {item.export_url ? (
        <a
          href={item.export_url}
          className="inline-flex w-fit items-center gap-1.5 rounded-sm text-sm font-medium underline-offset-4 hover:underline focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
        >
          <DownloadIcon aria-hidden="true" className="size-4" />
          {t("dataRequests.portal.download")}
        </a>
      ) : null}
    </li>
  )
}
