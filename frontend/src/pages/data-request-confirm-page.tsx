import { useMutation } from "@tanstack/react-query"
import { CircleCheckIcon, SearchXIcon, ShieldCheckIcon } from "lucide-react"
import { useTranslation } from "react-i18next"
import { useParams } from "react-router"

import { confirmRequest } from "@/api/data-requests"
import { ApiError, errorMessage } from "@/api/errors"
import { LanguageMenu } from "@/components/language-menu"
import { ThemeMenu } from "@/components/theme-menu"
import { Button } from "@/components/ui/button"
import { useDocumentTitle } from "@/hooks/use-document-title"
import { shortDate } from "@/lib/format"

/**
 * The link in the email that confirms a data request. Confirming is a click, not
 * the visit: a mail scanner opening links doesn't confirm anything.
 */
export function DataRequestConfirmPage() {
  const { t, i18n } = useTranslation()
  const { token = "" } = useParams()
  const confirm = useMutation({ mutationFn: () => confirmRequest(token) })
  useDocumentTitle(t("dataRequests.confirm.title"))
  const notFound =
    confirm.error instanceof ApiError && confirm.error.status === 404

  return (
    <div className="flex min-h-svh flex-col">
      <header className="border-b">
        <div className="mx-auto flex h-16 w-full max-w-xl items-center justify-end gap-1 px-6">
          <LanguageMenu />
          <ThemeMenu />
        </div>
      </header>
      <main
        id="main"
        className="mx-auto flex w-full max-w-xl flex-1 flex-col gap-6 px-6 py-16"
      >
        {confirm.isSuccess ? (
          <div className="flex flex-col gap-3" role="status">
            <CircleCheckIcon
              aria-hidden="true"
              className="size-6 text-success"
            />
            <h1 className="text-[28px] leading-tight font-semibold tracking-[-0.03em] text-balance">
              {t("dataRequests.confirm.done", {
                reference: confirm.data.reference,
              })}
            </h1>
            <p className="text-pretty text-muted-foreground">
              {t("dataRequests.confirm.doneBody", {
                company: confirm.data.company,
                kind: t(
                  `dataRequests.kinds.${confirm.data.kind}`
                ).toLowerCase(),
                date: confirm.data.due_on
                  ? shortDate(confirm.data.due_on, i18n.language)
                  : "",
              })}
            </p>
          </div>
        ) : notFound ? (
          <div className="flex flex-col gap-3">
            <SearchXIcon
              aria-hidden="true"
              className="size-6 text-muted-foreground"
            />
            <h1 className="text-[28px] leading-tight font-semibold tracking-[-0.03em]">
              {t("dataRequests.confirm.invalid")}
            </h1>
            <p className="text-pretty text-muted-foreground">
              {t("dataRequests.confirm.invalidHint")}
            </p>
          </div>
        ) : (
          <div className="flex flex-col gap-4">
            <ShieldCheckIcon
              aria-hidden="true"
              className="size-6 text-muted-foreground"
            />
            <h1 className="text-[28px] leading-tight font-semibold tracking-[-0.03em]">
              {t("dataRequests.confirm.title")}
            </h1>
            <p className="text-pretty text-muted-foreground">
              {t("dataRequests.confirm.body")}
            </p>
            {confirm.isError ? (
              <p role="alert" className="text-sm text-destructive">
                {errorMessage(t, confirm.error)}
              </p>
            ) : null}
            <div>
              <Button
                disabled={confirm.isPending}
                onClick={() => confirm.mutate()}
              >
                {confirm.isPending
                  ? t("dataRequests.confirm.confirming")
                  : t("dataRequests.confirm.action")}
              </Button>
            </div>
          </div>
        )}
      </main>
    </div>
  )
}
