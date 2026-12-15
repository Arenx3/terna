/**
 * An email template's body as blocks: each paragraph is a block, and a paragraph
 * that is only a private link (the portal, the questions) is a link block. The
 * blocks are saved as the same text the API has always taken: paragraphs split
 * by a blank line, data as `{{ name }}` tokens.
 */

export const TOKEN = /\{\{\s*([^{}]*?)\s*\}\}/g

/** Data that become a private link when the email goes out. */
export const LINK_VARIABLES = ["portal.url", "answers.url"] as const

/** The data any email can still carry when it's written for one person: filled in as it goes out. */
export const PERSON_VARIABLES = [
  "candidate.first_name",
  "candidate.full_name",
  "job.title",
  "company.name",
  "portal.url",
]
export type LinkVariable = (typeof LINK_VARIABLES)[number]

export type EmailBlock =
  | { key: string; kind: "text"; text: string }
  | { key: string; kind: "link"; variable: LinkVariable }

let next = 0
export const blockKey = () => `block-${++next}`

const isLink = (name: string): name is LinkVariable =>
  LINK_VARIABLES.some((variable) => variable === name)

export function parseBlocks(body: string): EmailBlock[] {
  return body
    .replace(/\r\n/g, "\n")
    .split(/\n{2,}/)
    .map((paragraph) => paragraph.replace(/^\n+|\n+$/g, ""))
    .filter((paragraph) => paragraph.trim())
    .map((paragraph) => {
      const only = /^\s*\{\{\s*([^{}]*?)\s*\}\}\s*$/.exec(paragraph)
      return only && isLink(only[1])
        ? { key: blockKey(), kind: "link", variable: only[1] }
        : { key: blockKey(), kind: "text", text: paragraph }
    })
}

export function serializeBlocks(blocks: EmailBlock[]): string {
  return blocks
    .map((block) =>
      block.kind === "link" ? `{{ ${block.variable} }}` : block.text.trim()
    )
    .filter(Boolean)
    .join("\n\n")
}

/** Text and data, in order: what a field shows as words and chips. */
export type Piece = { text: string } | { variable: string }

export function piecesOf(text: string): Piece[] {
  const pieces: Piece[] = []
  let last = 0
  for (const match of text.matchAll(TOKEN)) {
    const at = match.index ?? 0
    if (at > last) pieces.push({ text: text.slice(last, at) })
    pieces.push({ variable: match[1] })
    last = at + match[0].length
  }
  if (last < text.length) pieces.push({ text: text.slice(last) })
  return pieces
}

/** The i18n key of each piece of data's plain name ("Nombre", "Puesto"). */
export const DATA_LABELS = {
  "candidate.first_name": "emails.data.candidate_first_name",
  "candidate.full_name": "emails.data.candidate_full_name",
  "job.title": "emails.data.job_title",
  "company.name": "emails.data.company_name",
  "stage.name": "emails.data.stage_name",
  "interview.title": "emails.data.interview_title",
  "interview.when": "emails.data.interview_when",
  "interview.where": "emails.data.interview_where",
  "answers.deadline": "emails.data.answers_deadline",
  "answers.url": "emails.data.answers_url",
  "portal.url": "emails.data.portal_url",
} as const

export type DataVariable = keyof typeof DATA_LABELS

export const isData = (variable: string): variable is DataVariable =>
  variable in DATA_LABELS

/** A link block's i18n key part: `portal.url` → `portal_url`. */
export const LINK_KEYS = {
  "portal.url": "portal_url",
  "answers.url": "answers_url",
} as const satisfies Record<LinkVariable, string>
