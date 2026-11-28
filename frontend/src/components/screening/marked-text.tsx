import type { ReactNode } from "react"
import { useTranslation } from "react-i18next"

/**
 * The marker over words inside a line: it keeps to the word, so the spaces and
 * the brackets around it stay visible ("de Kubernetes (GKE)").
 */
export const INLINE = "marker bg-transparent mx-0! px-[0.08em]!"

/** What the server puts where data is hidden (blind review): one per character. */
const HIDDEN = /█+/g

/** Spans as [start, end) pairs, sorted and merged where they touch. */
export function mergeSpans(spans: number[][]): [number, number][] {
  const out: [number, number][] = []
  for (const [start, end] of [...spans].sort((a, b) => a[0] - b[0])) {
    const last = out.at(-1)
    if (last && start <= last[1]) last[1] = Math.max(last[1], end)
    else out.push([start, end])
  }
  return out
}

/** Plain text, with each hidden stretch shown as a quiet chip instead of blocks. */
function Plain({ text }: { text: string }) {
  const { t } = useTranslation()
  const parts: ReactNode[] = []
  let cursor = 0
  for (const match of text.matchAll(HIDDEN)) {
    const start = match.index ?? 0
    if (start > cursor) parts.push(text.slice(cursor, start))
    parts.push(
      <span
        key={start}
        className="rounded-sm border border-dashed border-muted-foreground/40 px-1 text-[0.6875rem] font-medium tracking-wide whitespace-nowrap text-muted-foreground uppercase"
      >
        {t("blind.hiddenChip")}
      </span>
    )
    cursor = start + match[0].length
  }
  parts.push(text.slice(cursor))
  return <>{parts}</>
}

/**
 * Text with the highlighter run over the evidence: the exact words a
 * requirement was met by, where they are in the line.
 */
export function MarkedText({
  text,
  spans,
  draw = false,
}: {
  text: string
  spans: number[][]
  /** Sweep the stroke in, once, the first time the evidence is shown. */
  draw?: boolean
}) {
  const parts: ReactNode[] = []
  let cursor = 0
  mergeSpans(spans).forEach(([start, end], index) => {
    if (start > cursor)
      parts.push(<Plain key={`p${cursor}`} text={text.slice(cursor, start)} />)
    parts.push(
      <mark
        key={start}
        className={draw ? `${INLINE} marker-draw` : INLINE}
        style={draw ? { animationDelay: `${index * 120}ms` } : undefined}
      >
        {text.slice(start, end)}
      </mark>
    )
    cursor = end
  })
  parts.push(<Plain key={`p${cursor}`} text={text.slice(cursor)} />)
  return <>{parts}</>
}
