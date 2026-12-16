import { useEffect, useRef } from "react"

const CURRENT = '[aria-current="page"], [aria-selected="true"]'
/** How far from the edge the current item stays: clear of the 2rem fade. */
const ROOM = 32

/**
 * A row that scrolls sideways: marks it `data-more-start` / `data-more-end`
 * while items hide past that edge (the `fade-edges` utility fades it), and
 * keeps the current item in view when `current` changes or the items resize
 * (a count or the web font loading late). Returns the row's ref.
 */
export function useScrollEdges<T extends HTMLElement>(current?: unknown) {
  const ref = useRef<T>(null)

  useEffect(() => {
    const row = ref.current
    if (!row) return
    const edges = () => {
      const end = row.scrollWidth - row.clientWidth
      row.toggleAttribute("data-more-start", row.scrollLeft > 1)
      row.toggleAttribute("data-more-end", row.scrollLeft < end - 1)
    }
    // Scrolls the row only, never the page.
    const reveal = () => {
      const item = row.querySelector<HTMLElement>(CURRENT)
      if (item) {
        const box = row.getBoundingClientRect()
        const at = item.getBoundingClientRect()
        if (at.left < box.left + ROOM)
          row.scrollLeft -= box.left + ROOM - at.left
        else if (at.right > box.right - ROOM)
          row.scrollLeft += at.right - (box.right - ROOM)
      }
      edges()
    }
    reveal()
    row.addEventListener("scroll", edges, { passive: true })
    const resize = new ResizeObserver(reveal)
    for (const box of [row, ...row.children]) resize.observe(box)
    let live = true
    void document.fonts.ready.then(() => live && reveal())
    return () => {
      live = false
      row.removeEventListener("scroll", edges)
      resize.disconnect()
    }
  }, [current])

  return ref
}
