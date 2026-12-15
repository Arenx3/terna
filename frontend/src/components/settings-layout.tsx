import { useTranslation } from "react-i18next"
import { Navigate, NavLink, Outlet } from "react-router"

import { useRole } from "@/auth/roles"
import { cn } from "@/lib/utils"

const SECTIONS = [
  { to: "/team", label: "nav.team", who: "anyone" },
  { to: "/settings/pipeline", label: "nav.pipeline", who: "manager" },
  { to: "/settings/emails", label: "nav.emails", who: "jobs" },
  { to: "/settings/synonyms", label: "nav.dictionary", who: "jobs" },
  { to: "/settings/privacy", label: "nav.privacy", who: "admin" },
  { to: "/settings/audit", label: "nav.audit", who: "admin" },
] as const

/** The company's settings this person can open, in the order they're shown. */
export function useSettingsSections() {
  const { canSeeJobs, canManageJobs, isAdmin } = useRole()
  const allowed = {
    anyone: true,
    manager: canManageJobs,
    jobs: canSeeJobs,
    admin: isAdmin,
  }
  return SECTIONS.filter((section) => allowed[section.who])
}

/** Paths under the one Settings entry of the sidebar. */
export const SETTINGS_PATHS = ["/settings", "/team"]

/**
 * The company's settings, one place: every section is a tab at the top, so
 * moving between them is one click and the sidebar keeps to the daily work.
 */
export function SettingsLayout() {
  const { t } = useTranslation()
  const sections = useSettingsSections()
  const tab = ({ isActive }: { isActive: boolean }) =>
    cn(
      "-mb-px inline-flex items-center border-b-2 px-1 pb-2.5 text-sm font-medium transition-colors focus-visible:rounded-sm focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none",
      isActive
        ? "border-foreground text-foreground"
        : "border-transparent text-muted-foreground hover:text-foreground"
    )

  return (
    <div className="flex flex-col gap-8">
      <nav
        aria-label={t("nav.settings")}
        className="-mt-4 flex [scrollbar-width:none] gap-6 overflow-x-auto overflow-y-hidden border-b *:shrink-0"
      >
        {sections.map((section) => (
          <NavLink key={section.to} to={section.to} className={tab}>
            {t(section.label)}
          </NavLink>
        ))}
      </nav>
      <Outlet />
    </div>
  )
}

/** /settings itself: the first section this person can open. */
export function SettingsIndex() {
  const [first] = useSettingsSections()
  return <Navigate to={first?.to ?? "/"} replace />
}
