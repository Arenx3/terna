import { useMutation, useQueryClient } from "@tanstack/react-query"
import { CheckIcon, CopyIcon, LinkIcon } from "lucide-react"
import { useRef, useState } from "react"
import { useTranslation } from "react-i18next"

import { errorMessage } from "@/api/errors"
import {
  SHARE_DAYS,
  shareShortlist,
  type ShareDays,
  type Shortlist,
} from "@/api/shortlists"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group"
import { shortDate } from "@/lib/format"

/**
 * Share the terna with the hiring manager: a signed link that lasts as long as
 * chosen, and opens only for the job's team. Sharing again moves its expiry.
 */
export function ShareDialog({
  data,
  queryKey,
  open,
  onOpenChange,
}: {
  data: Shortlist
  queryKey: readonly unknown[]
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  const { t, i18n } = useTranslation()
  const queryClient = useQueryClient()
  const [days, setDays] = useState<ShareDays>(7)
  const [copied, setCopied] = useState(false)
  const field = useRef<HTMLInputElement>(null)
  const share = useMutation({
    mutationFn: () => shareShortlist(data.job.id, days),
    onSuccess: () => queryClient.invalidateQueries({ queryKey }),
  })
  const made = share.data
  const link = made ? `${window.location.origin}${made.path}` : ""
  const manager = data.job.hiring_manager

  async function copy() {
    try {
      await navigator.clipboard.writeText(link)
    } catch {
      // No clipboard (an insecure origin, or denied): select it to copy by hand.
      field.current?.focus()
      return
    }
    setCopied(true)
    window.setTimeout(() => setCopied(false), 2000)
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!next) share.reset()
        onOpenChange(next)
      }}
    >
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>{t("terna.share.title")}</DialogTitle>
          <DialogDescription>
            {manager
              ? t("terna.share.description", { name: manager })
              : t("terna.share.noManager")}
          </DialogDescription>
        </DialogHeader>

        {made ? (
          <div className="flex flex-col gap-2">
            <div className="flex items-center gap-2">
              <Input
                ref={field}
                readOnly
                value={link}
                aria-label={t("terna.share.link")}
                onFocus={(event) => event.currentTarget.select()}
                className="h-8 min-w-0 flex-1 font-mono text-xs"
              />
              <Button size="sm" variant="outline" onClick={() => void copy()}>
                {copied ? (
                  <CheckIcon data-icon="inline-start" aria-hidden="true" />
                ) : (
                  <CopyIcon data-icon="inline-start" aria-hidden="true" />
                )}
                {copied ? t("terna.share.copied") : t("terna.share.copy")}
              </Button>
            </div>
            <p
              role="status"
              className="text-xs text-pretty text-muted-foreground"
            >
              {manager
                ? t("terna.share.sentTo", {
                    name: manager,
                    date: shortDate(made.expires_at, i18n.language),
                  })
                : t("terna.share.until", {
                    date: shortDate(made.expires_at, i18n.language),
                  })}
            </p>
          </div>
        ) : (
          <div className="flex flex-wrap items-center justify-between gap-3">
            <span className="text-sm text-muted-foreground">
              {t("terna.share.expiresIn")}
            </span>
            <ToggleGroup
              value={[String(days)]}
              onValueChange={(next) => {
                if (next[0]) setDays(Number(next[0]) as ShareDays)
              }}
              aria-label={t("terna.share.expiresIn")}
              variant="outline"
              size="sm"
              spacing={0}
            >
              {SHARE_DAYS.map((option) => (
                <ToggleGroupItem
                  key={option}
                  value={String(option)}
                  className="h-8 px-2.5 text-xs text-muted-foreground data-pressed:bg-secondary data-pressed:text-foreground"
                >
                  {t("answers.clip.days", { count: option })}
                </ToggleGroupItem>
              ))}
            </ToggleGroup>
          </div>
        )}

        {share.isError ? (
          <p role="alert" className="text-sm text-destructive">
            {errorMessage(t, share.error)}
          </p>
        ) : null}

        <DialogFooter>
          {made ? (
            <Button variant="outline" onClick={() => onOpenChange(false)}>
              {t("terna.share.done")}
            </Button>
          ) : (
            <Button disabled={share.isPending} onClick={() => share.mutate()}>
              <LinkIcon data-icon="inline-start" aria-hidden="true" />
              {share.isPending
                ? t("terna.share.sharing")
                : t("terna.share.action")}
            </Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
