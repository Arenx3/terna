import { useTranslation } from "react-i18next"

import { initials } from "@/lib/format"

/** Anything that says who a candidate is, or that they're hidden in a blind review. */
type Named = {
  blind: boolean
  alias: string
  candidate: { full_name: string }
}

/**
 * How to call a candidate on screen. In a blind review the API sends no name:
 * the candidate is "Candidatura #A7F3", the same for the whole team.
 */
export function useCandidateName() {
  const { t } = useTranslation()
  return (item: Named) =>
    item.blind
      ? t("blind.alias", { code: item.alias })
      : item.candidate.full_name
}

/** The avatar's letters: none to give away in a blind review. */
export function candidateInitials(item: Named) {
  return item.blind ? "#" : initials(item.candidate.full_name)
}
