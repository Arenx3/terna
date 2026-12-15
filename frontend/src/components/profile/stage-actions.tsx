import { ArrowRightIcon, ChevronDownIcon } from "lucide-react"
import { useTranslation } from "react-i18next"

import type { Profile } from "@/api/profile"
import type { BoardActions } from "@/components/board/job-board"
import { useStageLabel } from "@/components/jobs/stages-editor"
import { Button } from "@/components/ui/button"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"

/**
 * The decision, where the person is read: the next stage in one click, reject
 * through the board's dialog, or any other stage from a menu.
 */
export function StageActions({
  profile,
  actions,
}: {
  profile: Profile
  actions: BoardActions
}) {
  const { t } = useTranslation()
  const label = useStageLabel()
  // The board's copy moves at once, so the buttons follow before the save returns.
  const application = actions.applications.find(
    (item) => item.id === profile.id
  )
  if (!application) return null

  const { stages, request } = actions
  const current = application.stage
  const closed = current.kind === "rejected" || current.kind === "hired"
  const index = stages.findIndex((stage) => stage.id === current.id)
  const following = stages[index + 1]
  const next =
    !closed && following && following.kind !== "rejected" ? following : null
  const reject =
    current.kind === "rejected"
      ? null
      : stages.find((stage) => stage.kind === "rejected")
  const others = stages.filter(
    (stage) =>
      stage.id !== current.id &&
      stage.id !== next?.id &&
      stage.id !== reject?.id
  )

  return (
    <div
      role="group"
      aria-label={t("profile.decide.label")}
      className="flex flex-wrap items-center gap-2"
    >
      {next ? (
        <Button size="sm" onClick={() => request(application, next)}>
          {t("profile.decide.next", { stage: label(next) })}
          <ArrowRightIcon data-icon="inline-end" aria-hidden="true" />
        </Button>
      ) : null}
      {reject ? (
        <Button
          size="sm"
          variant="outline"
          onClick={() => request(application, reject)}
        >
          {t("profile.decide.reject")}
        </Button>
      ) : null}
      {others.length ? (
        <DropdownMenu>
          <DropdownMenuTrigger render={<Button size="sm" variant="ghost" />}>
            {t("profile.decide.other")}
            <ChevronDownIcon data-icon="inline-end" aria-hidden="true" />
          </DropdownMenuTrigger>
          <DropdownMenuContent align="start" className="min-w-44">
            <DropdownMenuGroup>
              <DropdownMenuLabel>{t("board.moveTo")}</DropdownMenuLabel>
              {others.map((stage) => (
                <DropdownMenuItem
                  key={stage.id}
                  onClick={() => request(application, stage)}
                >
                  {label(stage)}
                </DropdownMenuItem>
              ))}
            </DropdownMenuGroup>
          </DropdownMenuContent>
        </DropdownMenu>
      ) : null}
    </div>
  )
}
