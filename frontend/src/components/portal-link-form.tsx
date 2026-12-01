import { useMutation } from "@tanstack/react-query"
import { MailCheckIcon } from "lucide-react"
import { useId, useState, type FormEvent } from "react"
import { useTranslation } from "react-i18next"

import { errorMessage } from "@/api/errors"
import { requestLink } from "@/api/portal"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"

/**
 * For someone who already applied: the link to their portal, sent to the address
 * they applied with. The answer is the same whether or not that address applied.
 */
export function PortalLinkForm({ slug }: { slug: string }) {
  const { t } = useTranslation()
  const ids = { title: useId(), email: useId(), hint: useId() }
  const [email, setEmail] = useState("")
  const ask = useMutation({ mutationFn: () => requestLink(slug, email.trim()) })

  function submit(event: FormEvent) {
    event.preventDefault()
    if (email.trim()) ask.mutate()
  }

  return (
    <section aria-labelledby={ids.title} className="flex flex-col gap-3">
      <h2 id={ids.title} className="text-base font-semibold">
        {t("portal.ask.title")}
      </h2>
      {ask.isSuccess ? (
        <p role="status" className="flex items-start gap-2 text-sm text-pretty">
          <MailCheckIcon
            aria-hidden="true"
            className="mt-0.5 size-4 shrink-0 text-success"
          />
          {t("portal.ask.sent")}
        </p>
      ) : (
        <>
          <p
            id={ids.hint}
            className="text-sm text-pretty text-muted-foreground"
          >
            {t("portal.ask.hint")}
          </p>
          <form
            onSubmit={submit}
            className="flex max-w-md flex-col gap-2 sm:flex-row"
          >
            <label htmlFor={ids.email} className="sr-only">
              {t("portal.ask.email")}
            </label>
            <Input
              id={ids.email}
              type="email"
              name="email"
              autoComplete="email"
              spellCheck={false}
              required
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              placeholder={t("portal.ask.placeholder")}
              aria-describedby={ids.hint}
              className="h-9 sm:flex-1"
            />
            {/* Outlined: the marker on this page belongs to applying. */}
            <Button
              type="submit"
              variant="outline"
              disabled={ask.isPending}
              className="h-9"
            >
              {ask.isPending ? t("portal.ask.sending") : t("portal.ask.send")}
            </Button>
          </form>
          {ask.isError ? (
            <p role="alert" className="text-sm text-destructive">
              {errorMessage(t, ask.error) || t("portal.ask.failed")}
            </p>
          ) : null}
        </>
      )}
    </section>
  )
}
