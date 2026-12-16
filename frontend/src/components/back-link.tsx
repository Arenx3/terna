import { ArrowLeftIcon } from "lucide-react"
import { Link, type LinkProps } from "react-router"

import { cn } from "@/lib/utils"

/**
 * The way back up, above a page's title. Its hit area is 24px tall (WCAG
 * 2.5.8) while the text keeps its own line height.
 */
export function BackLink({ className, children, ...props }: LinkProps) {
  return (
    <Link
      {...props}
      className={cn(
        "-my-0.5 inline-flex w-fit items-center gap-1.5 rounded-md py-0.5 text-sm text-muted-foreground transition-colors hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none",
        className
      )}
    >
      <ArrowLeftIcon aria-hidden="true" className="size-4" />
      {children}
    </Link>
  )
}
