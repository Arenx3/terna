import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { CheckIcon, ListPlusIcon, PlusIcon, Trash2Icon } from "lucide-react"
import { useState } from "react"
import { useTranslation } from "react-i18next"

import { errorMessage } from "@/api/errors"
import { competenciesQuery, saveCompetencies } from "@/api/scorecards"
import { useSession } from "@/auth/session"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Skeleton } from "@/components/ui/skeleton"
import { Textarea } from "@/components/ui/textarea"

type Item = { name: string; guidance: string }

const MAX = 12

/**
 * What this job's interviews judge, each with what to look for. Every scorecard
 * starts from this list; ones already written keep what they had.
 */
export function CompetenciesEditor({
  jobId,
  requirements,
  readOnly,
}: {
  jobId: string
  requirements: string[]
  readOnly: boolean
}) {
  const { t } = useTranslation()
  const { session } = useSession()
  const companyId = session?.company.id ?? ""
  const saved = useQuery(competenciesQuery(companyId, jobId))

  if (saved.isPending) return <Skeleton className="h-32 w-full" />
  if (saved.isError) {
    return (
      <p role="alert" className="text-sm text-destructive">
        {errorMessage(t, saved.error)}
      </p>
    )
  }
  return (
    <Form
      companyId={companyId}
      jobId={jobId}
      initial={saved.data.map(({ name, guidance }) => ({
        name,
        guidance: guidance ?? "",
      }))}
      requirements={requirements}
      readOnly={readOnly}
    />
  )
}

function Form({
  companyId,
  jobId,
  initial,
  requirements,
  readOnly,
}: {
  companyId: string
  jobId: string
  initial: Item[]
  requirements: string[]
  readOnly: boolean
}) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const [items, setItems] = useState<Item[]>(initial)
  const save = useMutation({
    mutationFn: () =>
      saveCompetencies(
        jobId,
        items.filter((item) => item.name.trim())
      ),
    onSuccess: (rows) =>
      queryClient.setQueryData(
        competenciesQuery(companyId, jobId).queryKey,
        rows
      ),
  })
  const dirty = JSON.stringify(items) !== JSON.stringify(initial)
  const unused = requirements.filter(
    (text) =>
      text.trim() &&
      !items.some(
        (item) => item.name.trim().toLowerCase() === text.trim().toLowerCase()
      )
  )

  const update = (index: number, patch: Partial<Item>) =>
    setItems((current) =>
      current.map((item, i) => (i === index ? { ...item, ...patch } : item))
    )

  return (
    <div className="flex flex-col gap-3">
      {items.length === 0 ? (
        <p className="text-sm text-pretty text-muted-foreground">
          {t("jobs.editor.competencies.empty")}
        </p>
      ) : (
        <ol className="flex flex-col gap-2">
          {items.map((item, index) => (
            <li
              key={index}
              className="grid gap-2 rounded-lg border p-3 sm:grid-cols-[1fr_auto]"
            >
              <div className="flex flex-col gap-2">
                <Input
                  value={item.name}
                  maxLength={120}
                  disabled={readOnly}
                  autoComplete="off"
                  aria-label={t("jobs.editor.competencies.name", {
                    n: index + 1,
                  })}
                  placeholder={t("jobs.editor.competencies.namePlaceholder")}
                  onChange={(event) =>
                    update(index, { name: event.target.value })
                  }
                />
                <Textarea
                  value={item.guidance}
                  maxLength={1000}
                  rows={2}
                  disabled={readOnly}
                  aria-label={t("jobs.editor.competencies.guidance", {
                    n: index + 1,
                  })}
                  placeholder={t(
                    "jobs.editor.competencies.guidancePlaceholder"
                  )}
                  onChange={(event) =>
                    update(index, { guidance: event.target.value })
                  }
                  className="text-[13px]"
                />
              </div>
              {readOnly ? null : (
                <Button
                  variant="ghost"
                  size="icon-sm"
                  aria-label={t("jobs.editor.competencies.remove", {
                    name: item.name || index + 1,
                  })}
                  onClick={() =>
                    setItems((current) => current.filter((_, i) => i !== index))
                  }
                >
                  <Trash2Icon aria-hidden="true" />
                </Button>
              )}
            </li>
          ))}
        </ol>
      )}
      {readOnly ? null : (
        <div className="flex flex-wrap items-center gap-2">
          <Button
            variant="outline"
            size="sm"
            disabled={items.length >= MAX}
            onClick={() =>
              setItems((current) => [...current, { name: "", guidance: "" }])
            }
          >
            <PlusIcon data-icon="inline-start" aria-hidden="true" />
            {t("jobs.editor.competencies.add")}
          </Button>
          {unused.length > 0 ? (
            <Button
              variant="ghost"
              size="sm"
              disabled={items.length >= MAX}
              onClick={() =>
                setItems((current) =>
                  [
                    ...current,
                    ...unused.map((name) => ({ name, guidance: "" })),
                  ].slice(0, MAX)
                )
              }
            >
              <ListPlusIcon data-icon="inline-start" aria-hidden="true" />
              {t("jobs.editor.competencies.fromRequirements")}
            </Button>
          ) : null}
          <Button
            size="sm"
            className="ml-auto"
            disabled={!dirty || save.isPending}
            onClick={() => save.mutate()}
          >
            {save.isPending
              ? t("jobs.editor.competencies.saving")
              : t("jobs.editor.competencies.save")}
          </Button>
        </div>
      )}
      {save.isSuccess && !dirty ? (
        <p
          role="status"
          className="flex items-center gap-1.5 self-end text-xs text-muted-foreground"
        >
          <CheckIcon aria-hidden="true" className="size-3.5 text-success" />
          {t("jobs.editor.competencies.saved")}
        </p>
      ) : null}
      {save.isError ? (
        <p role="alert" className="text-sm text-destructive">
          {errorMessage(t, save.error)}
        </p>
      ) : null}
    </div>
  )
}
