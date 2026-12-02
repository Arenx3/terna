import { EyeOffIcon } from "lucide-react"
import { useTranslation } from "react-i18next"

import type {
  PanelScorecards as PanelData,
  Recommendation,
  Scorecard,
} from "@/api/scorecards"
import { fillSlots } from "@/lib/slots"
import { cn } from "@/lib/utils"

/** A score as four steps, filled up to it: comparable at a glance, down a column. */
export function ScoreSteps({ score }: { score: number | null | undefined }) {
  const { t } = useTranslation()
  return (
    <span
      role="img"
      aria-label={
        score
          ? t("scorecards.scoreLabel", {
              score,
              label: t(`scorecards.scale.s${score as 1 | 2 | 3 | 4}`),
            })
          : t("scorecards.noScore")
      }
      className="inline-flex shrink-0 items-center gap-0.5"
    >
      {[1, 2, 3, 4].map((step) => (
        <span
          key={step}
          aria-hidden="true"
          className={cn(
            "h-2.5 w-1.5 rounded-[1px]",
            score && step <= score ? "bg-foreground" : "bg-foreground/15"
          )}
        />
      ))}
    </span>
  )
}

const LEANING: Record<Recommendation, string> = {
  strong_yes: "text-success",
  yes: "text-success",
  no: "text-destructive",
  strong_no: "text-destructive",
}

/**
 * What the panel wrote about a candidate, competency by competency, each score
 * with its evidence. Whoever still owes their own scorecard reads nothing here
 * but a note: the API doesn't send them the rest.
 */
export function PanelScorecards({ data }: { data: PanelData }) {
  const { t } = useTranslation()
  const sent = data.scorecards.filter((card) => card.status === "submitted")
  const names = [
    ...new Set(sent.flatMap((card) => card.ratings.map((r) => r.name))),
  ]

  if (data.owed) {
    return (
      <p className="flex items-start gap-2 rounded-lg border border-dashed px-4 py-3 text-sm text-pretty text-muted-foreground">
        <EyeOffIcon aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
        {t("scorecards.owed")}
      </p>
    )
  }
  if (sent.length === 0) return null

  return (
    <section aria-labelledby="panel-scorecards" className="flex flex-col gap-4">
      <h3 id="panel-scorecards" className="text-sm font-semibold">
        {t("scorecards.panelTitle")}
      </h3>
      <ul className="flex flex-wrap gap-x-4 gap-y-1.5">
        {sent.map((card) => (
          <li key={card.id} className="flex items-center gap-1.5 text-sm">
            <span className="font-medium">{card.interviewer_name}</span>
            {card.recommendation ? (
              <span
                className={cn(
                  "text-xs",
                  LEANING[card.recommendation as Recommendation]
                )}
              >
                {t(
                  `scorecards.recommendations.${card.recommendation as Recommendation}`
                )}
              </span>
            ) : null}
            {card.history.length > 0 ? (
              <span className="text-xs text-faint-foreground">
                {t("scorecards.corrected")}
              </span>
            ) : null}
          </li>
        ))}
      </ul>
      <dl className="flex flex-col divide-y rounded-lg border">
        {names.map((name) => (
          <div key={name} className="flex flex-col gap-2 px-4 py-3">
            <dt className="text-sm font-medium">{name}</dt>
            {sent.map((card) => (
              <Entry key={card.id} card={card} name={name} />
            ))}
          </div>
        ))}
      </dl>
      {sent.some((card) => card.summary) ? (
        <div className="flex flex-col gap-2">
          {sent
            .filter((card) => card.summary)
            .map((card) => (
              <p key={card.id} className="text-sm text-pretty">
                {fillSlots(t("scorecards.saidBy"), {
                  name: (
                    <span className="font-medium">{card.interviewer_name}</span>
                  ),
                  summary: (
                    <span className="text-muted-foreground">
                      {card.summary}
                    </span>
                  ),
                })}
              </p>
            ))}
        </div>
      ) : null}
    </section>
  )
}

function Entry({ card, name }: { card: Scorecard; name: string }) {
  const rating = card.ratings.find((r) => r.name === name)
  if (!rating) return null
  return (
    <dd className="grid grid-cols-[8rem_auto_1fr] items-baseline gap-3 text-sm max-sm:grid-cols-[1fr_auto] max-sm:gap-y-1">
      <span className="truncate text-muted-foreground">
        {card.interviewer_name}
      </span>
      <ScoreSteps score={rating.score} />
      <span className="text-pretty max-sm:col-span-2">
        {rating.justification}
      </span>
    </dd>
  )
}
