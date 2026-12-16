import type { ReactNode } from "react"
import { NavLink, useLocation, type NavLinkProps } from "react-router"

import { useScrollEdges } from "@/hooks/use-scroll-edges"
import { cn } from "@/lib/utils"

/**
 * A page's sections as underlined tabs. On a phone the row scrolls sideways:
 * the edge that hides more tabs fades, and the current tab stays in view.
 */
export function PageTabs({
  label,
  className,
  children,
}: {
  label: string
  className?: string
  children: ReactNode
}) {
  const { pathname } = useLocation()
  const row = useScrollEdges<HTMLDivElement>(pathname)

  return (
    <nav aria-label={label} className={cn("border-b", className)}>
      <div
        ref={row}
        className="flex [scrollbar-width:none] gap-6 overflow-x-auto overflow-y-hidden fade-edges *:shrink-0"
      >
        {children}
      </div>
    </nav>
  )
}

export function PageTab({ className, ...props }: NavLinkProps) {
  return (
    <NavLink
      {...props}
      className={({ isActive }) =>
        cn(
          "-mb-px inline-flex items-center gap-2 border-b-2 px-1 pb-2.5 text-sm font-medium transition-colors focus-visible:rounded-sm focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none",
          isActive
            ? "border-foreground text-foreground"
            : "border-transparent text-muted-foreground hover:text-foreground",
          typeof className === "string" ? className : undefined
        )
      }
    />
  )
}
