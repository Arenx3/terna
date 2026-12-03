import { useQuery } from "@tanstack/react-query"
import { ArrowLeftIcon } from "lucide-react"
import type { ReactNode } from "react"
import { useTranslation } from "react-i18next"
import { Link, useParams } from "react-router"

import { careersQuery } from "@/api/careers"
import { publicNoticeQuery } from "@/api/privacy"
import { CareersNotice } from "@/components/careers-notice"
import { Skeleton } from "@/components/ui/skeleton"

const SECTIONS = [
  ["who", "whoBody"],
  ["what", "whatBody"],
  ["why", "whyBody"],
  ["ai", "aiBody"],
  ["keep", "keepBody"],
  ["rights", "rightsBody"],
] as const

/**
 * The company's own notice, as written: "## " starts a heading, a blank line a new
 * paragraph. Plain text only; nothing in it is ever read as HTML.
 */
function Written({ text }: { text: string }) {
  const blocks: ReactNode[] = []
  text
    .split(/\n{2,}/)
    .map((block) => block.trim())
    .filter(Boolean)
    .forEach((block, index) => {
      const [first, ...rest] = block.split("\n")
      if (first.startsWith("## ")) {
        blocks.push(
          <h2
            key={`h${index}`}
            className="text-lg font-semibold tracking-[-0.01em]"
          >
            {first.slice(3)}
          </h2>
        )
        if (rest.length) {
          blocks.push(
            <p
              key={`p${index}`}
              className="text-base leading-7 whitespace-pre-line text-foreground/90"
            >
              {rest.join("\n")}
            </p>
          )
        }
      } else {
        blocks.push(
          <p
            key={`p${index}`}
            className="text-base leading-7 whitespace-pre-line text-foreground/90"
          >
            {block}
          </p>
        )
      }
    })
  return <div className="flex flex-col gap-3">{blocks}</div>
}

/** The privacy notice candidates accept when they apply (LFPDPPP / GDPR). */
export function PrivacyNoticePage() {
  const { t, i18n } = useTranslation()
  const { slug = "" } = useParams()
  const careers = useQuery(careersQuery(slug))
  const notice = useQuery(publicNoticeQuery(slug))

  if (careers.isPending || notice.isPending) {
    return <Skeleton className="h-96 w-full" />
  }
  if (careers.isError || notice.isError) return <CareersNotice notFound />

  const company = careers.data.company.name
  const data = notice.data
  // The company's text in the reader's language when it wrote one, else Spanish.
  const english = i18n.language.startsWith("en") && data.body_en.trim()
  const written = english ? data.body_en : data.body_es
  return (
    <article className="flex flex-col gap-8">
      <title>{`${t("careers.privacy.title")} · ${company}`}</title>
      <Link
        to={`/careers/${slug}`}
        className="inline-flex w-fit items-center gap-1.5 rounded-md text-sm text-muted-foreground transition-colors hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
      >
        <ArrowLeftIcon aria-hidden="true" className="size-4" />
        {t("careers.allJobs")}
      </Link>
      <header className="flex flex-col gap-2">
        <h1 className="text-[32px] leading-tight font-semibold tracking-[-0.03em] text-balance">
          {t("careers.privacy.title")}
        </h1>
        <p className="text-sm text-faint-foreground">
          {t("careers.privacy.version", { version: data.version })}
        </p>
      </header>
      {data.custom ? (
        <div lang={english ? "en" : "es"}>
          <Written text={written} />
        </div>
      ) : (
        SECTIONS.map(([title, body]) => (
          <section key={title} className="flex flex-col gap-2">
            <h2 className="text-lg font-semibold tracking-[-0.01em]">
              {t(`careers.privacy.${title}`)}
            </h2>
            <p className="text-base leading-7 text-foreground/90">
              {t(`careers.privacy.${body}`, { company })}
            </p>
          </section>
        ))
      )}
    </article>
  )
}
