import { useMutation } from "@tanstack/react-query"
import { useId, useState, type FormEvent } from "react"
import { useTranslation } from "react-i18next"

import { errorMessage } from "@/api/errors"
import { holdApplication } from "@/api/privacy"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Textarea } from "@/components/ui/textarea"

/** Keep an application past the retention policy, saying the legal reason. */
export function HoldDialog({
  applicationId,
  name,
  open,
  onOpenChange,
  onDone,
}: {
  applicationId: number
  name: string
  open: boolean
  onOpenChange: (open: boolean) => void
  onDone: () => void
}) {
  const { t } = useTranslation()
  const ids = { reason: useId(), error: useId() }
  const [reason, setReason] = useState("")
  const [missing, setMissing] = useState(false)
  const hold = useMutation({
    mutationFn: () => holdApplication(applicationId, reason.trim()),
    onSuccess: () => {
      onDone()
      onOpenChange(false)
      setReason("")
    },
  })
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!reason.trim()) {
      setMissing(true)
      event.currentTarget.querySelector("textarea")?.focus()
      return
    }
    hold.mutate()
  }
  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!next) {
          hold.reset()
          setMissing(false)
        }
        onOpenChange(next)
      }}
    >
      <DialogContent className="sm:max-w-md">
        <form onSubmit={submit} className="flex flex-col gap-4">
          <DialogHeader>
            <DialogTitle>{t("privacy.hold.title", { name })}</DialogTitle>
            <DialogDescription>
              {t("privacy.hold.description")}
            </DialogDescription>
          </DialogHeader>
          <div className="flex flex-col gap-1.5">
            <label htmlFor={ids.reason} className="text-sm font-medium">
              {t("privacy.hold.reason")}
            </label>
            <Textarea
              id={ids.reason}
              name="reason"
              autoComplete="off"
              rows={3}
              maxLength={1000}
              value={reason}
              placeholder={t("privacy.hold.placeholder")}
              aria-invalid={missing || undefined}
              aria-describedby={missing ? ids.error : undefined}
              onChange={(event) => {
                setReason(event.target.value)
                setMissing(false)
              }}
            />
            {missing ? (
              <p
                id={ids.error}
                role="alert"
                className="text-sm text-destructive"
              >
                {t("privacy.hold.reasonRequired")}
              </p>
            ) : null}
          </div>
          {hold.isError ? (
            <p role="alert" className="text-sm text-destructive">
              {errorMessage(t, hold.error)}
            </p>
          ) : null}
          <DialogFooter>
            <Button
              type="button"
              variant="ghost"
              onClick={() => onOpenChange(false)}
            >
              {t("privacy.hold.cancel")}
            </Button>
            <Button type="submit" disabled={hold.isPending}>
              {hold.isPending
                ? t("privacy.hold.saving")
                : t("privacy.hold.confirm")}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
