import {
  useEffect,
  useImperativeHandle,
  useLayoutEffect,
  useRef,
  type KeyboardEvent,
  type Ref,
} from "react"
import { CircleAlertIcon } from "lucide-react"
import { useTranslation } from "react-i18next"

import { unknownVariables } from "@/api/messaging"
import {
  DATA_LABELS,
  isData,
  piecesOf,
  TOKEN,
} from "@/components/emails/email-blocks"
import { cn } from "@/lib/utils"

/** The drag payload of a data chip. */
export const VARIABLE_TYPE = "application/x-terna-variable"

export type TokenFieldHandle = {
  focus: (at?: "start" | "end") => void
  insertVariable: (variable: string) => void
}

/** A token field that stands alone, framed like an input. */
export const FIELD =
  "rounded-lg border border-input bg-transparent focus-visible:border-ring focus-visible:ring-2 focus-visible:ring-ring aria-invalid:border-destructive aria-invalid:ring-3 aria-invalid:ring-destructive/20 dark:bg-input/30"

const CHIP =
  "mx-px inline-block rounded-md px-1.5 align-baseline text-[0.92em] leading-snug font-medium whitespace-nowrap ring-1 select-none"
const KNOWN = "bg-accent text-accent-foreground ring-primary/30"
const UNKNOWN = "bg-destructive/10 text-destructive ring-destructive/45"

/** Plain text from the field's nodes: chips back to `{{ name }}`, line breaks to "\n". */
function serialize(node: Node): string {
  let out = ""
  node.childNodes.forEach((child) => {
    if (child.nodeType === Node.TEXT_NODE) {
      out += (child.nodeValue ?? "")
        .replace(/\u00a0/g, " ")
        .replace(/\u200b/g, "")
    } else if (child instanceof HTMLElement) {
      if (child.dataset.variable) out += `{{ ${child.dataset.variable} }}`
      else if (child.tagName === "BR") out += "\n"
      else {
        const block = child.tagName === "DIV" || child.tagName === "P"
        out +=
          (block && out && !out.endsWith("\n") ? "\n" : "") + serialize(child)
      }
    }
  })
  return out
}

function caretRangeAt(x: number, y: number): Range | null {
  const doc = document as Document & {
    caretPositionFromPoint?: (
      x: number,
      y: number
    ) => { offsetNode: Node; offset: number } | null
  }
  if (doc.caretPositionFromPoint) {
    const position = doc.caretPositionFromPoint(x, y)
    if (!position) return null
    const range = document.createRange()
    range.setStart(position.offsetNode, position.offset)
    range.collapse(true)
    return range
  }
  return document.caretRangeFromPoint?.(x, y) ?? null
}

/**
 * A text field where data are chips: a word with a plain name ("Nombre",
 * "Puesto") that stays whole as you type around it. Its value is text with
 * `{{ name }}` tokens; a token typed by hand turns into a chip when the field
 * loses focus, red when that data does not exist.
 */
export function TokenField({
  ref,
  value,
  onChange,
  variables,
  label,
  multiline = false,
  readOnly = false,
  placeholder,
  describedBy,
  onFocus,
  onSplit,
  onRemoveEmpty,
  className,
}: {
  ref?: Ref<TokenFieldHandle>
  value: string
  onChange: (value: string) => void
  /** The data this email can use; any other token shows red. */
  variables: string[]
  label: string
  multiline?: boolean
  readOnly?: boolean
  placeholder?: string
  describedBy?: string
  onFocus?: () => void
  /** Enter: the text before and after the caret, to start a new block. */
  onSplit?: (before: string, after: string) => void
  /** Backspace in an empty field. */
  onRemoveEmpty?: () => void
  className?: string
}) {
  const { t, i18n } = useTranslation()
  const node = useRef<HTMLDivElement>(null)
  const emitted = useRef<string | null>(null)
  const saved = useRef<Range | null>(null)
  const unknown = value
    .match(TOKEN)
    ?.some((token) => !variables.includes(token.replace(/[{}\s]/g, "")))

  const chip = (variable: string) => {
    const known = variables.includes(variable) && isData(variable)
    const span = document.createElement("span")
    span.contentEditable = "false"
    span.dataset.variable = variable
    span.className = cn(CHIP, known ? KNOWN : UNKNOWN)
    span.textContent = isData(variable) ? t(DATA_LABELS[variable]) : variable
    if (known) span.title = t("emails.dataFilled")
    return span
  }

  function draw(text: string) {
    const field = node.current
    if (!field) return
    const nodes: Node[] = []
    for (const piece of piecesOf(text)) {
      if ("variable" in piece) {
        nodes.push(chip(piece.variable))
        continue
      }
      piece.text.split("\n").forEach((line, index) => {
        if (index) nodes.push(document.createElement("br"))
        if (line) nodes.push(document.createTextNode(line))
      })
    }
    // A caret can't rest after a chip that ends the field without a text node there.
    if (
      nodes.at(-1) instanceof HTMLElement &&
      (nodes.at(-1) as HTMLElement).dataset.variable
    ) {
      nodes.push(document.createTextNode("\u200b"))
    }
    field.replaceChildren(...nodes)
    emitted.current = text
  }

  // Redraw only when the value changes from outside, so the caret stays put while typing.
  useLayoutEffect(() => {
    if (value !== emitted.current) draw(value)
  })
  // Chip names follow the interface language.
  useLayoutEffect(() => {
    draw(value)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [i18n.language, variables.join()])

  useEffect(() => {
    const remember = () => {
      const selection = document.getSelection()
      const field = node.current
      if (selection?.rangeCount && field?.contains(selection.anchorNode)) {
        saved.current = selection.getRangeAt(0).cloneRange()
      }
    }
    document.addEventListener("selectionchange", remember)
    return () => document.removeEventListener("selectionchange", remember)
  }, [])

  function emit() {
    const field = node.current
    if (!field) return
    let text = serialize(field)
    if (!multiline) text = text.replace(/\n/g, " ")
    text = text.replace(/\n+$/, "")
    if (!text) field.replaceChildren()
    emitted.current = text
    onChange(text)
  }

  function place(range: Range) {
    const selection = document.getSelection()
    selection?.removeAllRanges()
    selection?.addRange(range)
  }

  function edge(at: "start" | "end") {
    const range = document.createRange()
    range.selectNodeContents(node.current!)
    range.collapse(at === "start")
    return range
  }

  function insertVariable(variable: string, at?: Range | null) {
    const field = node.current
    if (!field || readOnly) return
    field.focus()
    const range =
      at && field.contains(at.startContainer)
        ? at
        : saved.current && field.contains(saved.current.startContainer)
          ? saved.current
          : edge("end")
    range.deleteContents()
    const element = chip(variable)
    range.insertNode(element)
    let after: Node = element
    if (
      !element.nextSibling ||
      element.nextSibling.nodeType !== Node.TEXT_NODE
    ) {
      after = document.createTextNode("\u200b")
      element.after(after)
    }
    const caret = document.createRange()
    if (after === element) caret.setStartAfter(element)
    else caret.setStart(after, after.nodeValue?.length ?? 0)
    caret.collapse(true)
    place(caret)
    emit()
  }

  useImperativeHandle(ref, () => ({
    focus: (at = "end") => {
      node.current?.focus()
      place(edge(at))
    },
    insertVariable: (variable) => insertVariable(variable),
  }))

  function onKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    const field = node.current
    if (!field) return
    if (event.key === "Enter") {
      event.preventDefault()
      if (!multiline) return
      // Without blocks to split into, Enter is a line break, as in any text box.
      if (event.shiftKey || !onSplit) {
        document.execCommand("insertLineBreak")
        return
      }
      const selection = document.getSelection()
      if (!selection?.rangeCount) return
      const rest = selection.getRangeAt(0).cloneRange()
      rest.deleteContents()
      rest.setEnd(field, field.childNodes.length)
      const after = serialize(rest.extractContents()).replace(/^\n+/, "")
      const before = serialize(field).replace(/\n+$/, "")
      emitted.current = before
      onSplit(before, after)
      return
    }
    if (
      event.key === "Backspace" &&
      onRemoveEmpty &&
      !serialize(field).trim()
    ) {
      event.preventDefault()
      onRemoveEmpty()
    }
  }

  return (
    <div
      ref={node}
      role="textbox"
      tabIndex={readOnly ? -1 : 0}
      aria-label={label}
      aria-multiline={multiline || undefined}
      aria-readonly={readOnly || undefined}
      aria-invalid={unknown || undefined}
      aria-describedby={describedBy}
      data-placeholder={placeholder}
      contentEditable={!readOnly}
      suppressContentEditableWarning
      spellCheck
      onInput={emit}
      onFocus={onFocus}
      onBlur={() => {
        // A token typed by hand becomes a chip.
        if (/\{\{[^{}]*\}\}/.test(node.current?.textContent ?? "")) draw(value)
      }}
      onKeyDown={onKeyDown}
      onPaste={(event) => {
        event.preventDefault()
        const text = event.clipboardData.getData("text/plain")
        document.execCommand(
          "insertText",
          false,
          multiline
            ? text.replace(/\n{2,}/g, "\n")
            : text.replace(/\s*\n\s*/g, " ")
        )
      }}
      onDragOver={(event) => {
        if (event.dataTransfer.types.includes(VARIABLE_TYPE))
          event.preventDefault()
      }}
      onDrop={(event) => {
        const variable = event.dataTransfer.getData(VARIABLE_TYPE)
        if (!variable) return
        event.preventDefault()
        insertVariable(variable, caretRangeAt(event.clientX, event.clientY))
      }}
      className={cn(
        "min-w-0 rounded-md px-2.5 py-1.5 text-sm leading-relaxed break-words outline-none max-md:text-[16px]",
        "empty:before:pointer-events-none empty:before:text-faint-foreground empty:before:content-[attr(data-placeholder)]",
        multiline
          ? "min-h-9 whitespace-pre-wrap"
          : // A long subject scrolls inside the field, never widens what holds it.
            "overflow-hidden whitespace-nowrap [contain:inline-size] max-md:py-2",
        readOnly && "text-muted-foreground",
        className
      )}
    />
  )
}

/** Data in the text that can't be filled in here, said by name; nothing when all of it can. */
export function UnknownData({
  id,
  text,
  variables,
}: {
  id?: string
  text: string
  variables: string[]
}) {
  const { t } = useTranslation()
  const unknown = unknownVariables(text, variables)
  if (!unknown.length) return null
  const names = unknown
    .map((name) => (isData(name) ? `“${t(DATA_LABELS[name])}”` : name))
    .join(", ")
  return (
    <p
      id={id}
      role="alert"
      className="flex items-center gap-1.5 text-sm text-destructive"
    >
      <CircleAlertIcon aria-hidden="true" className="size-4 shrink-0" />
      {t("emails.unknownVariable", { names, count: unknown.length })}
    </p>
  )
}

/** A piece of data to place in the text: click it, or drag it where it goes. */
export function DataChip({
  variable,
  onInsert,
  disabled,
}: {
  variable: string
  onInsert: (variable: string) => void
  disabled?: boolean
}) {
  const { t } = useTranslation()
  return (
    <button
      type="button"
      draggable={!disabled}
      disabled={disabled}
      onMouseDown={(event) => event.preventDefault()}
      onClick={() => onInsert(variable)}
      onDragStart={(event) => {
        event.dataTransfer.setData(VARIABLE_TYPE, variable)
        event.dataTransfer.setData("text/plain", `{{ ${variable} }}`)
        event.dataTransfer.effectAllowed = "copy"
      }}
      title={t("emails.dataFilled")}
      className={cn(
        CHIP,
        KNOWN,
        "cursor-grab py-0.5 text-sm transition-colors hover:bg-accent/70 focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none active:cursor-grabbing disabled:cursor-default disabled:opacity-50"
      )}
    >
      {isData(variable) ? t(DATA_LABELS[variable]) : variable}
    </button>
  )
}
