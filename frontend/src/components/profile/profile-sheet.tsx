import { useId } from "react"
import {
  useLocation,
  useNavigate,
  useOutletContext,
  useParams,
} from "react-router"

import type { BoardActions } from "@/components/board/job-board"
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
  // Over the board, the board lends its moves; over a search, there are none.
  const actions = useOutletContext<BoardActions | undefined>()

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
        className="w-full overflow-y-auto p-6 data-[side=right]:w-full data-[side=right]:sm:max-w-2xl data-[side=right]:xl:max-w-5xl"
      >
        {/* Labelled by the candidate's name, the panel's visible heading. */}
        <CandidateProfile
          key={applicationId}
          applicationId={Number(applicationId)}
          headingId={headingId}
          actions={actions}
        />
      </SheetContent>
    </Sheet>
  )
}
