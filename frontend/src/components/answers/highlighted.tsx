import { Fragment } from "react"

/**
 * Text with the stretches that matched a search under the marker: the evidence
 * that this is what was looked for. `spans` are [start, end] offsets, in order.
 */
export function Highlighted({
  text,
  spans,
}: {
  text: string
  spans: number[][]
}) {
  const parts: { text: string; marked: boolean }[] = []
  let at = 0
  for (const [start, end] of spans) {
    if (start < at || end > text.length || start >= end) continue
    if (start > at) parts.push({ text: text.slice(at, start), marked: false })
    parts.push({ text: text.slice(start, end), marked: true })
    at = end
  }
  if (at < text.length) parts.push({ text: text.slice(at), marked: false })

  return (
    <>
      {parts.map((part, index) =>
        part.marked ? (
          <mark key={index} className="marker bg-transparent">
            {part.text}
          </mark>
        ) : (
          <Fragment key={index}>{part.text}</Fragment>
        )
      )}
    </>
  )
}
