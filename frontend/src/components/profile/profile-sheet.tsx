import { useId } from "react"
import { useLocation, useNavigate, useParams } from "react-router"

import { CandidateProfile } from "@/components/profile/candidate-profile"
import { Sheet, SheetContent } from "@/components/ui/sheet"

/**
 * A candidate over their job's board, or over a search of its answers. It has
 * its own URL, so it can be shared or reloaded; closing it goes back to what was
 * under it (the search too), focus and all.
 */
export function ProfileSheet() {
  const { applicationId = "" } = useParams()
  const { pathname, search } = useLocation()
  const navigate = useNavigate()
  const under = pathname.replace(/\/[^/]+\/?$/, "")
  const query = new URLSearchParams(search).get("q")
  const headingId = useId()

  return (
    <Sheet
      open
      onOpenChange={(open) => {
        if (!open) {
          void navigate(
            query ? `${under}?${new URLSearchParams({ q: query })}` : under
          )
        }
      }}
    >
      <SheetContent
        side="right"
        aria-labelledby={headingId}
        className="w-full overflow-y-auto p-6 data-[side=right]:w-full data-[side=right]:sm:max-w-2xl"
      >
        {/* Labelled by the candidate's name, the panel's visible heading. */}
        <CandidateProfile
          key={applicationId}
          applicationId={Number(applicationId)}
          headingId={headingId}
        />
      </SheetContent>
    </Sheet>
  )
}
