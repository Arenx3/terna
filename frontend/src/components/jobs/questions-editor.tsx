import {
  ArrowDownIcon,
  ArrowUpIcon,
  FileTextIcon,
  MicIcon,
  PlusIcon,
  VideoIcon,
  XIcon,
} from "lucide-react"
import { useId } from "react"
import { useTranslation } from "react-i18next"

import { ANSWER_FORMATS, type AnswerFormat } from "@/api/answers"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Textarea } from "@/components/ui/textarea"
import { cn } from "@/lib/utils"

export type DraftQuestion = {
  key: string
  id?: number | null
  text: string
  formats: AnswerFormat[]
  prep_seconds: number
  max_seconds: number
  max_chars: number
  attempts: number
}

export const MAX_QUESTIONS = 10

export const FORMAT_ICONS = {
  text: FileTextIcon,
  audio: MicIcon,
  video: VideoIcon,
} as const

export function blankQuestion(): DraftQuestion {
  return {
    key: crypto.randomUUID(),
    text: "",
    formats: ["text", "audio", "video"],
    prep_seconds: 30,
    max_seconds: 120,
    max_chars: 1500,
    attempts: 2,
  }
}

/**
 * The questions a candidate answers on their own time. Each one says which
 * formats it takes; the candidate chooses among them.
 */
export function QuestionsEditor({
  value,
  onChange,
  disabled = false,
}: {
  value: DraftQuestion[]
  onChange: (next: DraftQuestion[]) => void
  disabled?: boolean
}) {
  const { t } = useTranslation()

  function update(key: string, patch: Partial<DraftQuestion>) {
    onChange(value.map((q) => (q.key === key ? { ...q, ...patch } : q)))
  }

  function move(index: number, by: -1 | 1) {
    const next = [...value]
    const [item] = next.splice(index, 1)
    next.splice(index + by, 0, item)
    onChange(next)
  }

  return (
    <div className="flex flex-col gap-3">
      {value.length === 0 ? (
        <p className="rounded-lg border border-dashed px-4 py-6 text-center text-sm text-muted-foreground">
          {t("jobs.editor.questions.empty")}
        </p>
      ) : (
        <ol className="flex flex-col gap-3">
          {value.map((question, index) => (
            <QuestionRow
              key={question.key}
              question={question}
              index={index}
              count={value.length}
              disabled={disabled}
              onChange={(patch) => update(question.key, patch)}
              onMove={(by) => move(index, by)}
              onRemove={() =>
                onChange(value.filter((other) => other.key !== question.key))
              }
            />
          ))}
        </ol>
      )}
      {disabled ? null : (
        <div>
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={value.length >= MAX_QUESTIONS}
            onClick={() => onChange([...value, blankQuestion()])}
          >
            <PlusIcon data-icon="inline-start" aria-hidden="true" />
            {t("jobs.editor.questions.add")}
          </Button>
        </div>
      )}
    </div>
  )
}

function QuestionRow({
  question,
  index,
  count,
  disabled,
  onChange,
  onMove,
  onRemove,
}: {
  question: DraftQuestion
  index: number
  count: number
  disabled: boolean
  onChange: (patch: Partial<DraftQuestion>) => void
  onMove: (by: -1 | 1) => void
  onRemove: () => void
}) {
  const { t } = useTranslation()
  const ids = {
    text: useId(),
    prep: useId(),
    max: useId(),
    chars: useId(),
    attempts: useId(),
  }
  const n = index + 1
  const records = question.formats.some((f) => f !== "text")
  const writes = question.formats.includes("text")

  function toggle(format: AnswerFormat) {
    const has = question.formats.includes(format)
    // At least one format: the last one can't be turned off.
    if (has && question.formats.length === 1) return
    onChange({
      formats: ANSWER_FORMATS.filter((f) =>
        f === format ? !has : question.formats.includes(f)
      ),
    })
  }

  const number = (
    id: string,
    label: string,
    value: number,
    patch: (v: number) => Partial<DraftQuestion>,
    min: number,
    max: number
  ) => (
    <div className="flex flex-col gap-1">
      <label htmlFor={id} className="text-xs text-muted-foreground">
        {label}
      </label>
      <Input
        id={id}
        type="number"
        inputMode="numeric"
        min={min}
        max={max}
        value={value}
        onChange={(event) => onChange(patch(Number(event.target.value) || 0))}
        disabled={disabled}
        className="h-8 w-24 tabular-nums"
      />
    </div>
  )

  return (
    <li className="flex flex-col gap-3 rounded-lg border p-3">
      <div className="flex items-start gap-2">
        <span
          aria-hidden="true"
          className="mt-2 w-5 shrink-0 text-right font-mono text-xs text-faint-foreground tabular-nums"
        >
          {n}
        </span>
        <div className="flex min-w-0 flex-1 flex-col gap-1">
          <label htmlFor={ids.text} className="sr-only">
            {t("jobs.editor.questions.text", { n })}
          </label>
          <Textarea
            id={ids.text}
            value={question.text}
            onChange={(event) => onChange({ text: event.target.value })}
            placeholder={t("jobs.editor.questions.placeholder")}
            maxLength={500}
            rows={2}
            disabled={disabled}
          />
        </div>
        {disabled ? null : (
          <div className="flex shrink-0 flex-col gap-0.5">
            <Button
              type="button"
              variant="ghost"
              size="icon-xs"
              disabled={index === 0}
              onClick={() => onMove(-1)}
              aria-label={t("jobs.editor.questions.up", { n })}
            >
              <ArrowUpIcon aria-hidden="true" />
            </Button>
            <Button
              type="button"
              variant="ghost"
              size="icon-xs"
              disabled={index === count - 1}
              onClick={() => onMove(1)}
              aria-label={t("jobs.editor.questions.down", { n })}
            >
              <ArrowDownIcon aria-hidden="true" />
            </Button>
            <Button
              type="button"
              variant="ghost"
              size="icon-xs"
              onClick={onRemove}
              aria-label={t("jobs.editor.questions.remove", { n })}
              className="text-faint-foreground hover:text-foreground"
            >
              <XIcon aria-hidden="true" />
            </Button>
          </div>
        )}
      </div>
      <div className="flex flex-wrap items-end gap-x-5 gap-y-3 pl-7">
        <fieldset className="flex flex-col gap-1">
          <legend className="mb-1 text-xs text-muted-foreground">
            {t("jobs.editor.questions.formats")}
          </legend>
          <div className="flex gap-1">
            {ANSWER_FORMATS.map((format) => {
              const Icon = FORMAT_ICONS[format]
              return (
                <label
                  key={format}
                  className={cn(
                    "flex h-8 cursor-pointer items-center gap-1.5 rounded-md border px-2.5 text-xs transition-colors has-checked:border-primary-edge has-checked:bg-muted has-checked:text-foreground has-focus-visible:ring-2 has-focus-visible:ring-ring",
                    "text-muted-foreground",
                    disabled && "cursor-default"
                  )}
                >
                  <input
                    type="checkbox"
                    className="sr-only"
                    checked={question.formats.includes(format)}
                    onChange={() => toggle(format)}
                    disabled={disabled}
                  />
                  <Icon aria-hidden="true" className="size-3.5" />
                  {t(`answers.format.${format}`)}
                </label>
              )
            })}
          </div>
        </fieldset>
        {records
          ? number(
              ids.prep,
              t("jobs.editor.questions.prep"),
              question.prep_seconds,
              (v) => ({ prep_seconds: v }),
              0,
              300
            )
          : null}
        {records
          ? number(
              ids.max,
              t("jobs.editor.questions.max"),
              question.max_seconds,
              (v) => ({ max_seconds: v }),
              15,
              600
            )
          : null}
        {records
          ? number(
              ids.attempts,
              t("jobs.editor.questions.attempts"),
              question.attempts,
              (v) => ({ attempts: v }),
              1,
              5
            )
          : null}
        {writes
          ? number(
              ids.chars,
              t("jobs.editor.questions.chars"),
              question.max_chars,
              (v) => ({ max_chars: v }),
              100,
              5000
            )
          : null}
      </div>
    </li>
  )
}
