import type { CSSProperties, ReactNode } from "react"
import { cn } from "@/lib/utils"

import "./person-avatar.css"

const HUES = [30, 90, 150, 210, 270, 330] as const
/** What stands for a person whose identity is hidden. */
const HIDDEN = "#"

/** One of six hues by an FNV-1a hash of the name: the same person keeps the same color everywhere. */
export function personHue(name: string): number {
  let hash = 0x811c9dc5
  for (const char of name.normalize("NFC")) {
    hash ^= char.codePointAt(0) ?? 0
    hash = Math.imul(hash, 0x01000193) >>> 0
  }
  return HUES[hash % HUES.length]
}

/** The first letter of the first two words, "Mariana Robles" → "MR". */
export function initials(name: string): string {
  return name
    .trim()
    .split(/\s+/)
    .slice(0, 2)
    .map((word) => word.charAt(0))
    .join("")
    .toLocaleUpperCase()
}

const SIZES = {
  24: "size-6 text-xs",
  32: "size-8 text-xs",
  40: "size-10 text-sm",
  48: "size-12 text-lg",
  64: "size-16 text-xl tracking-tight",
} as const

type PersonAvatarProps = {
  name: string
  size?: keyof typeof SIZES
  online?: boolean
  /** In a blind review: a plain "#", no hue, nothing that hints at who it is. */
  anonymous?: boolean
  className?: string
}

/** A person's initials on their hue, with an optional presence dot. The name is for the hue; label the person next to it. */
function PersonAvatar({
  name,
  size = 32,
  online = false,
  anonymous = false,
  className,
}: PersonAvatarProps) {
  return (
    <span
      data-slot="person-avatar"
      aria-hidden="true"
      style={
        anonymous
          ? undefined
          : ({ "--person-h": personHue(name) } as CSSProperties)
      }
      className={cn(
        "relative inline-grid shrink-0 place-items-center rounded-full font-medium select-none",
        anonymous
          ? "border bg-muted text-muted-foreground"
          : "person-avatar bg-(--person-bg) text-(--person-fg)",
        SIZES[size],
        className
      )}
    >
      {anonymous ? HIDDEN : initials(name)}
      {online && (
        <span className="absolute -right-0.5 -bottom-0.5 size-3 rounded-full border-2 border-card bg-success" />
      )}
    </span>
  )
}

/** Avatars overlapping by 8 px, each ringed in the surface color, for the owners of a record. */
function AvatarStack({
  children,
  label,
  className,
}: {
  children: ReactNode
  label: string
  className?: string
}) {
  return (
    <span
      data-slot="avatar-stack"
      role="img"
      aria-label={label}
      className={cn(
        "inline-flex shrink-0 items-center *:ring-2 *:ring-card [&>*+*]:-ml-2",
        className
      )}
    >
      {children}
    </span>
  )
}

export { AvatarStack, PersonAvatar }
