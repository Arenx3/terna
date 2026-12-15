import { LinkIcon, PlusIcon, XIcon } from "lucide-react"
import { useEffect, useRef, type RefObject } from "react"
import { useTranslation } from "react-i18next"

import {
  blockKey,
  LINK_KEYS,
  LINK_VARIABLES,
  type EmailBlock,
  type LinkVariable,
} from "@/components/emails/email-blocks"
import {
  TokenField,
  type TokenFieldHandle,
} from "@/components/emails/token-field"
import { SortableList } from "@/components/jobs/sortable-list"
import { Button } from "@/components/ui/button"

/**
 * The message as boxes: each paragraph is one, a private link is one of its own.
 * Drag a box by its handle to reorder; Enter starts a new box, Backspace in an
 * empty one removes it.
 */
export function MessageBlocks({
  blocks,
  onChange,
  variables,
  readOnly,
  onFieldFocus,
  fields,
  describedBy,
}: {
  blocks: EmailBlock[]
  onChange: (blocks: EmailBlock[]) => void
  variables: string[]
  readOnly: boolean
  /** The box the data chips go into. */
  onFieldFocus: (field: TokenFieldHandle | null) => void
  fields: RefObject<Map<string, TokenFieldHandle>>
  describedBy?: string
}) {
  const { t } = useTranslation()
  // The box to focus once it has rendered: a new one, or the one before a removed one.
  const pending = useRef<{ key: string; at: "start" | "end" } | null>(null)
  useEffect(() => {
    if (!pending.current) return
    fields.current.get(pending.current.key)?.focus(pending.current.at)
    pending.current = null
  })

  const links = LINK_VARIABLES.filter((variable) =>
    variables.includes(variable)
  )
  const describe = (block: EmailBlock, index: number) =>
    block.kind === "link"
      ? `${index + 1}. ${t(`emails.blocks.link_${LINK_KEYS[block.variable]}`)}`
      : t("emails.blocks.paragraph", { n: index + 1 })

  const withText = (list: EmailBlock[], key: string, text: string) =>
    list.map((block) =>
      block.key === key && block.kind === "text" ? { ...block, text } : block
    )

  function update(key: string, text: string) {
    onChange(withText(blocks, key, text))
  }

  function insertAfter(
    index: number,
    block: EmailBlock,
    at: "start" | "end" = "end",
    list: EmailBlock[] = blocks
  ) {
    const next = [...list]
    next.splice(index + 1, 0, block)
    onChange(next)
    if (block.kind === "text") pending.current = { key: block.key, at }
  }

  function remove(index: number) {
    const next = blocks.filter((_, i) => i !== index)
    onChange(next)
    const previous = next[index - 1] ?? next[0]
    if (previous?.kind === "text")
      pending.current = { key: previous.key, at: "end" }
  }

  return (
    <div className="flex flex-col gap-2">
      <SortableList
        items={blocks}
        onReorder={onChange}
        disabled={readOnly}
        describe={describe}
        className="flex flex-col gap-2"
        renderItem={(block, index, handle) => (
          <div className="flex items-start gap-1 rounded-lg border bg-card p-1 transition-shadow focus-within:border-primary-edge focus-within:ring-2 focus-within:ring-ring/25">
            {readOnly ? null : handle}
            {block.kind === "text" ? (
              <TokenField
                ref={(field) => {
                  if (field) fields.current.set(block.key, field)
                  else fields.current.delete(block.key)
                }}
                value={block.text}
                onChange={(text) => update(block.key, text)}
                variables={variables}
                label={describe(block, index)}
                placeholder={t("emails.blocks.placeholder")}
                describedBy={describedBy}
                multiline
                readOnly={readOnly}
                onFocus={() =>
                  onFieldFocus(fields.current.get(block.key) ?? null)
                }
                onSplit={(before, after) =>
                  insertAfter(
                    index,
                    { key: blockKey(), kind: "text", text: after },
                    "start",
                    withText(blocks, block.key, before)
                  )
                }
                onRemoveEmpty={
                  blocks.length > 1 ? () => remove(index) : undefined
                }
                className="flex-1"
              />
            ) : (
              <LinkBlock variable={block.variable} />
            )}
            {readOnly ? null : (
              <Button
                type="button"
                variant="ghost"
                size="icon-sm"
                onClick={() => remove(index)}
                aria-label={t("emails.blocks.remove", { n: index + 1 })}
                className="mt-0.5 text-faint-foreground hover:text-foreground"
              >
                <XIcon aria-hidden="true" />
              </Button>
            )}
          </div>
        )}
      />
      {readOnly ? null : (
        <div className="flex flex-wrap gap-2">
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() =>
              insertAfter(blocks.length - 1, {
                key: blockKey(),
                kind: "text",
                text: "",
              })
            }
          >
            <PlusIcon aria-hidden="true" />
            {t("emails.blocks.addParagraph")}
          </Button>
          {links
            .filter(
              (variable) =>
                !blocks.some(
                  (block) =>
                    block.kind === "link" && block.variable === variable
                )
            )
            .map((variable) => (
              <Button
                key={variable}
                type="button"
                variant="outline"
                size="sm"
                onClick={() =>
                  insertAfter(blocks.length - 1, {
                    key: blockKey(),
                    kind: "link",
                    variable,
                  })
                }
              >
                <LinkIcon aria-hidden="true" />
                {t("emails.blocks.addLink", {
                  link: t(`emails.blocks.link_${LINK_KEYS[variable]}`),
                })}
              </Button>
            ))}
        </div>
      )}
    </div>
  )
}

function LinkBlock({ variable }: { variable: LinkVariable }) {
  const { t } = useTranslation()
  const key = LINK_KEYS[variable]
  return (
    <div className="flex min-w-0 flex-1 items-start gap-2.5 px-2.5 py-1.5">
      <span className="mt-0.5 grid size-6 shrink-0 place-items-center rounded-md bg-accent text-accent-foreground">
        <LinkIcon aria-hidden="true" className="size-3.5" />
      </span>
      <span className="flex min-w-0 flex-col gap-0.5">
        <span className="text-sm font-medium">
          {t(`emails.blocks.link_${key}`)}
        </span>
        <span className="text-xs text-muted-foreground">
          {t(`emails.blocks.linkHint_${key}`)}
        </span>
      </span>
    </div>
  )
}
