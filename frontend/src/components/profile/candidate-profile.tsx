import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import {
  ArrowRightIcon,
  CalendarCheckIcon,
  CalendarPlusIcon,
  CalendarXIcon,
  CircleAlertIcon,
  DownloadIcon,
  EllipsisIcon,
  EyeIcon,
  EyeOffIcon,
  InboxIcon,
  LockIcon,
  MailIcon,
  UndoIcon,
  UserPlusIcon,
  UsersIcon,
} from "lucide-react"
import { useEffect, useId, useState } from "react"
import { useTranslation } from "react-i18next"
import { Link, useSearchParams } from "react-router"

import type { RejectionReason } from "@/api/applications"
import { answersQuery } from "@/api/answers"
import { ApiError, errorMessage } from "@/api/errors"
import type { StageKind } from "@/api/jobs"
import { candidateEmailsQuery, type CandidateEmail } from "@/api/messaging"
import {
  commentsQuery,
  postComment,
  profileQuery,
  resumeUrl,
  revealCandidate,
  setInterviewers,
  timelineQuery,
  type CandidateComment,
  type Profile,
  type Teammate,
  type TimelineEvent,
} from "@/api/profile"
import { membersQuery } from "@/api/team"
import { useRole } from "@/auth/roles"
import { useSession } from "@/auth/session"
import type { BoardActions } from "@/components/board/job-board"
import { JobStatusBadge } from "@/components/jobs/job-status-badge"
import { CandidateAnswers } from "@/components/profile/candidate-answers"
import { CandidateInterviews } from "@/components/profile/candidate-interviews"
import {
  EmailItem,
  useEmailActions,
  WriteEmail,
} from "@/components/profile/candidate-emails"
import { ResumeTextView } from "@/components/profile/resume-text"
import { StageActions } from "@/components/profile/stage-actions"
import {
  ScreeningView,
  type Highlight,
} from "@/components/profile/screening-view"
import { useStageLabel } from "@/components/jobs/stages-editor"
import {
  mentionedIn,
  MentionTextarea,
} from "@/components/profile/mention-textarea"
import {
  AlertDialog,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog"
import { PersonAvatar } from "@/components/person-avatar"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  DropdownMenu,
  DropdownMenuCheckboxItem,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { Skeleton } from "@/components/ui/skeleton"
import { HoldDialog } from "@/components/privacy/hold-dialog"
import { HoldRow } from "@/components/privacy/hold-row"
import { TernaMembership } from "@/components/terna/terna-membership"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { Textarea } from "@/components/ui/textarea"
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group"
import { useCandidateName } from "@/lib/candidate"
import { relativeTime, shortDate } from "@/lib/format"

type Stage = { name: string; kind: StageKind }

const PROFILE_TABS = [
  "screening",
  "resume",
  "interviews",
  "activity",
  "applications",
] as const

/** Tabs that were folded into another: old links still land where the content lives. */
const MOVED_TABS: Record<string, (typeof PROFILE_TABS)[number]> = {
  answers: "interviews",
  emails: "activity",
}

/**
 * Everything about one candidate, for the people working on them: who they
 * are, where they stand, what happened, their résumé and the team's notes.
 * Used as a panel over the board and as a page of its own.
 */
export function CandidateProfile({
  applicationId,
  headingId,
  Heading = "h2",
  actions,
}: {
  applicationId: number
  headingId?: string
  Heading?: "h1" | "h2"
  /** Opened over the board: the person can be moved from here too. */
  actions?: BoardActions
}) {
  const { t } = useTranslation()
  const { session } = useSession()
  const companyId = session?.company.id ?? ""
  const profile = useQuery(profileQuery(companyId, applicationId))

  if (profile.isPending) return <ProfileSkeleton />
  if (profile.isError) {
    const missing =
      profile.error instanceof ApiError && profile.error.status === 404
    return (
      <p
        role="alert"
        className="flex items-center gap-2 text-sm text-muted-foreground"
      >
        <CircleAlertIcon aria-hidden="true" className="size-4" />
        {missing ? t("profile.notFound") : t("profile.loadError")}
      </p>
    )
  }
  return (
    <ProfileBody
      profile={profile.data}
      headingId={headingId}
      Heading={Heading}
      actions={actions}
    />
  )
}

function ProfileBody({
  profile,
  headingId,
  Heading,
  actions,
}: {
  profile: Profile
  headingId?: string
  Heading: "h1" | "h2"
  actions?: BoardActions
}) {
  const { t, i18n } = useTranslation()
  const stageLabel = useStageLabel()
  const { canSeeJobs } = useRole()
  const { candidate } = profile
  const name = useCandidateName()(profile)
  // The screening first: it's what a recruiter opens a candidate to check. A link
  // can ask for another tab (a notification opens the activity).
  const [params, setParams] = useSearchParams()
  const asked = params.get("tab")
  const requested = (asked && MOVED_TABS[asked]) || asked
  const others = profile.other_applications.length > 0
  const [tab, setTab] = useState(
    requested &&
      PROFILE_TABS.some((name) => name === requested) &&
      (requested !== "applications" || others)
      ? requested
      : profile.resume
        ? "screening"
        : "activity"
  )
  const [highlight, setHighlight] = useState<Highlight | null>(null)

  return (
    <div className="flex flex-col gap-6">
      <header className="flex flex-col gap-4">
        <div className="flex items-start gap-4">
          <PersonAvatar
            name={candidate.full_name || name}
            size={48}
            anonymous={profile.blind}
          />
          <div className="flex min-w-0 flex-col gap-1">
            <Heading
              id={headingId}
              className="text-2xl leading-tight font-semibold tracking-[-0.025em] break-words"
            >
              {name}
            </Heading>
            <p className="text-sm text-pretty text-muted-foreground">
              {t("profile.where", {
                stage: stageLabel(profile.stage),
                job: profile.job.title,
              })}
            </p>
            {profile.blind ? (
              <BlindNotice profile={profile} />
            ) : (
              <p className="flex flex-wrap gap-x-3 gap-y-1 text-sm text-muted-foreground">
                <a
                  href={`mailto:${candidate.email}`}
                  className="-my-0.5 py-0.5 underline-offset-4 hover:text-foreground hover:underline"
                  translate="no"
                >
                  {candidate.email}
                </a>
                {candidate.phone ? (
                  <a
                    href={`tel:${candidate.phone}`}
                    className="-my-0.5 py-0.5 underline-offset-4 hover:text-foreground hover:underline"
                  >
                    {candidate.phone}
                  </a>
                ) : null}
              </p>
            )}
            {profile.revealed ? (
              <p className="text-xs text-pretty text-faint-foreground">
                {t("blind.revealedBy", {
                  name: profile.revealed.by,
                  time: relativeTime(profile.revealed.at, i18n.language),
                  reason: profile.revealed.reason,
                })}
              </p>
            ) : null}
          </div>
        </div>
        {actions || profile.can_manage ? (
          <div className="flex flex-wrap items-center justify-between gap-2">
            {actions ? (
              <StageActions profile={profile} actions={actions} />
            ) : null}
            <div className="ml-auto flex items-center gap-1">
              <WriteEmail profile={profile} />
              <MoreActions profile={profile} canSeeJobs={canSeeJobs} />
            </div>
          </div>
        ) : null}
      </header>

      {/* Properties beside the tabs on a wide screen; above them on a narrow one. */}
      <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_15rem] xl:items-start">
        <Properties profile={profile} canSeeJobs={canSeeJobs} />
        <Tabs
          value={tab}
          onValueChange={(next) => {
            setTab(String(next))
            // The address says which tab is open, so it can be shared or reloaded.
            setParams(
              (current) => {
                current.set("tab", String(next))
                return current
              },
              { replace: true }
            )
          }}
          className="gap-5"
        >
          {/* On a phone the tabs scroll sideways when they don't fit. */}
          <TabsList
            variant="line"
            className="w-full [scrollbar-width:none] justify-start overflow-x-auto overflow-y-hidden border-b *:flex-none"
          >
            {profile.resume ? (
              <TabsTrigger value="screening">
                {t("profile.tabs.screening")}
              </TabsTrigger>
            ) : null}
            <TabsTrigger value="resume">{t("profile.tabs.resume")}</TabsTrigger>
            <TabsTrigger value="interviews">
              {t("profile.tabs.interviews")}
            </TabsTrigger>
            <TabsTrigger value="activity">
              {t("profile.tabs.activity")}
            </TabsTrigger>
            {/* Other jobs only when there are some: an empty tab is one more choice for nothing. */}
            {others ? (
              <TabsTrigger value="applications">
                {t("profile.tabs.applications")}
                <span className="font-mono text-xs text-faint-foreground tabular-nums">
                  {profile.other_applications.length}
                </span>
              </TabsTrigger>
            ) : null}
          </TabsList>
          {profile.resume ? (
            <TabsContent value="screening">
              <ScreeningView
                applicationId={profile.id}
                canManage={profile.can_manage}
                onShowInResume={(next) => {
                  setHighlight(next)
                  setTab("resume")
                  setParams(
                    (current) => {
                      current.set("tab", "resume")
                      return current
                    },
                    { replace: true }
                  )
                }}
              />
            </TabsContent>
          ) : null}
          <TabsContent value="interviews">
            <Assessments profile={profile} />
          </TabsContent>
          <TabsContent value="activity">
            <Activity profile={profile} />
          </TabsContent>
          <TabsContent value="resume">
            <ResumeViewer
              profile={profile}
              highlight={highlight}
              onClearHighlight={() => setHighlight(null)}
            />
          </TabsContent>
          {others ? (
            <TabsContent value="applications">
              <OtherApplications profile={profile} />
            </TabsContent>
          ) : null}
        </Tabs>
      </div>
    </div>
  )
}

/** Where the application stands and who is around it: a side panel on a wide screen. */
function Properties({
  profile,
  canSeeJobs,
}: {
  profile: Profile
  canSeeJobs: boolean
}) {
  const { t, i18n } = useTranslation()
  const stageLabel = useStageLabel()
  const row =
    "flex flex-col gap-1 xl:border-b xl:pb-3 xl:last:border-0 xl:last:pb-0"
  const term = "text-xs text-muted-foreground"
  return (
    <section
      aria-label={t("profile.properties")}
      className="xl:order-last xl:rounded-xl xl:border xl:bg-card xl:p-4"
    >
      <h3 className="sr-only xl:not-sr-only xl:mb-3 xl:text-sm xl:font-medium">
        {t("profile.properties")}
      </h3>
      <dl className="grid gap-3 text-sm sm:grid-cols-2 xl:grid-cols-1">
        <div className={row}>
          <dt className={term}>{t("profile.stage")}</dt>
          <dd className="flex flex-wrap items-center gap-1.5">
            <Badge
              variant={
                profile.stage.kind === "hired"
                  ? "success"
                  : profile.stage.kind === "rejected"
                    ? "secondary"
                    : "info"
              }
            >
              {stageLabel(profile.stage)}
            </Badge>
            {profile.rejection_reason ? (
              <Badge variant="outline" className="text-muted-foreground">
                {t(
                  `board.reasons.${profile.rejection_reason as RejectionReason}`
                )}
              </Badge>
            ) : null}
          </dd>
        </div>
        <div className={row}>
          <dt className={term}>{t("profile.job")}</dt>
          <dd>{profile.job.title}</dd>
        </div>
        <div className={row}>
          <dt className={term}>{t("profile.applied")}</dt>
          <dd>{shortDate(profile.created_at, i18n.language)}</dd>
        </div>
        <div className={row}>
          <dt className={term}>{t("profile.interviewers")}</dt>
          <dd>
            <Interviewers profile={profile} />
          </dd>
        </div>
        {canSeeJobs ? (
          <>
            <div className={row}>
              <dt className={term}>{t("terna.tab")}</dt>
              <dd>
                <TernaMembership profile={profile} />
              </dd>
            </div>
            {profile.hold_reason ? (
              <div className={row}>
                <dt className={term}>{t("privacy.hold.label")}</dt>
                <dd>
                  <HoldRow profile={profile} />
                </dd>
              </div>
            ) : null}
          </>
        ) : null}
      </dl>
    </section>
  )
}

/** Rare actions out of the way: today, keeping the person past the retention policy. */
function MoreActions({
  profile,
  canSeeJobs,
}: {
  profile: Profile
  canSeeJobs: boolean
}) {
  const { t } = useTranslation()
  const { session } = useSession()
  const queryClient = useQueryClient()
  const name = useCandidateName()(profile)
  const [holding, setHolding] = useState(false)
  if (!canSeeJobs || !profile.can_manage || profile.hold_reason) return null
  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger
          render={
            <Button
              variant="ghost"
              size="icon-sm"
              aria-label={t("profile.more")}
            >
              <EllipsisIcon aria-hidden="true" />
            </Button>
          }
        />
        <DropdownMenuContent align="end" className="w-max max-w-80">
          <DropdownMenuItem onClick={() => setHolding(true)}>
            <LockIcon aria-hidden="true" />
            {t("privacy.hold.action", { name })}
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      <HoldDialog
        applicationId={profile.id}
        name={name}
        open={holding}
        onOpenChange={setHolding}
        onDone={() =>
          void queryClient.invalidateQueries({
            queryKey: ["applications", session?.company.id ?? "", profile.id],
          })
        }
      />
    </>
  )
}

/**
 * How the candidate did: the written or recorded answers, when the job asks
 * questions, then the interviews with the team and their scorecards.
 */
function Assessments({ profile }: { profile: Profile }) {
  const { t } = useTranslation()
  const { session } = useSession()
  const answers = useQuery(answersQuery(session?.company.id ?? "", profile.id))
  const asked =
    answers.isError ||
    Boolean(
      answers.data && (answers.data.questions.length || answers.data.status)
    )
  const answersId = useId()
  const interviewsId = useId()
  return (
    <div className="flex flex-col gap-8">
      {asked ? (
        <section aria-labelledby={answersId} className="flex flex-col gap-3">
          <h3 id={answersId} className="text-sm font-medium">
            {t("profile.tabs.answers")}
          </h3>
          <CandidateAnswers profile={profile} />
        </section>
      ) : null}
      <section aria-labelledby={interviewsId} className="flex flex-col gap-3">
        <h3
          id={interviewsId}
          className={asked ? "text-sm font-medium" : "sr-only"}
        >
          {t("profile.tabs.interviews")}
        </h3>
        <CandidateInterviews profile={profile} />
      </section>
    </div>
  )
}

function Interviewers({ profile }: { profile: Profile }) {
  const { t } = useTranslation()
  const { session } = useSession()
  const { isAdmin, canManageJobs } = useRole()
  const queryClient = useQueryClient()
  const companyId = session?.company.id ?? ""
  const members = useQuery({
    ...membersQuery(companyId),
    enabled: canManageJobs,
  })
  const interviewerMembers = (members.data ?? []).filter(
    (member) => member.role === "interviewer"
  )
  const assigned = new Set(profile.interviewers.map((person) => person.id))

  const save = useMutation({
    mutationFn: (users: string[]) => setInterviewers(profile.id, users),
    onSuccess: () =>
      queryClient.invalidateQueries({
        queryKey: ["applications", companyId, profile.id],
      }),
  })

  const names = profile.interviewers
    .map((person) => person.full_name)
    .join(", ")
  const summary = (
    <span className={names ? "" : "text-faint-foreground"}>
      {names || t("profile.noInterviewers")}
    </span>
  )
  if (!profile.can_manage || !(isAdmin || canManageJobs)) return summary

  return (
    <div className="flex flex-wrap items-center gap-2">
      {summary}
      <DropdownMenu>
        <DropdownMenuTrigger
          render={
            <Button variant="ghost" size="xs" disabled={save.isPending}>
              <UserPlusIcon data-icon="inline-start" aria-hidden="true" />
              {t("profile.assign")}
            </Button>
          }
        />
        <DropdownMenuContent align="start" className="min-w-56">
          <DropdownMenuGroup>
            <DropdownMenuLabel>{t("profile.interviewers")}</DropdownMenuLabel>
            {interviewerMembers.length === 0 ? (
              <p className="px-2 py-1.5 text-sm text-muted-foreground">
                {t("profile.noInterviewerMembers")}
              </p>
            ) : (
              interviewerMembers.map((member) => (
                <DropdownMenuCheckboxItem
                  key={member.user.id}
                  checked={assigned.has(member.user.id)}
                  closeOnClick={false}
                  onCheckedChange={(checked) => {
                    const next = new Set(assigned)
                    if (checked) next.add(member.user.id)
                    else next.delete(member.user.id)
                    save.mutate([...next])
                  }}
                >
                  {member.user.full_name}
                </DropdownMenuCheckboxItem>
              ))
            )}
          </DropdownMenuGroup>
        </DropdownMenuContent>
      </DropdownMenu>
      {save.isError ? (
        <span role="alert" className="text-xs text-destructive">
          {t("profile.assignFailed")}
        </span>
      ) : null}
    </div>
  )
}

type Item =
  | { kind: "comment"; at: string; comment: CandidateComment }
  | { kind: "event"; at: string; event: TimelineEvent }
  | { kind: "email"; at: string; email: CandidateEmail }

function Activity({ profile }: { profile: Profile }) {
  const { t } = useTranslation()
  const { session } = useSession()
  const companyId = session?.company.id ?? ""
  const queryClient = useQueryClient()
  const comments = useQuery(commentsQuery(companyId, profile.id))
  const timeline = useQuery(timelineQuery(companyId, profile.id))
  const emails = useQuery(candidateEmailsQuery(companyId, profile.id))
  const act = useEmailActions(profile.id)
  const composerId = useId()
  const [draft, setDraft] = useState("")

  const send = useMutation({
    mutationFn: () =>
      postComment(profile.id, draft.trim(), mentionedIn(draft, profile.team)),
    onSuccess: (comment) => {
      queryClient.setQueryData(
        commentsQuery(companyId, profile.id).queryKey,
        (list: CandidateComment[] | undefined) => [...(list ?? []), comment]
      )
      setDraft("")
    },
  })

  const items: Item[] = [
    ...(comments.data ?? []).map((comment): Item => ({
      kind: "comment",
      at: comment.created_at,
      comment,
    })),
    ...(timeline.data ?? [])
      // This application's emails are on the timeline themselves, with their text.
      .filter(
        (event) =>
          !(
            event.type === "email.sent" &&
            event.entity_id === String(profile.id)
          )
      )
      .map((event): Item => ({ kind: "event", at: event.occurred_at, event })),
    ...(emails.data ?? []).map((email): Item => ({
      kind: "email",
      at: email.sent_at ?? email.scheduled_for ?? email.created_at,
      email,
    })),
  ].sort((a, b) => b.at.localeCompare(a.at))

  return (
    <div className="flex flex-col gap-5">
      <form
        className="flex flex-col gap-2"
        onSubmit={(event) => {
          event.preventDefault()
          if (draft.trim()) send.mutate()
        }}
      >
        <MentionTextarea
          id={composerId}
          value={draft}
          onChange={setDraft}
          people={profile.team}
          label={t("profile.commentLabel")}
          describedBy={`${composerId}-hint`}
          placeholder={t("profile.commentPlaceholder")}
          disabled={send.isPending}
          onSubmit={() => draft.trim() && send.mutate()}
        />
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p
            id={`${composerId}-hint`}
            className="text-xs text-faint-foreground"
          >
            {t("profile.commentHint")}
          </p>
          <Button
            type="submit"
            size="sm"
            disabled={!draft.trim() || send.isPending}
          >
            {send.isPending ? t("profile.commenting") : t("profile.comment")}
          </Button>
        </div>
        {send.isError ? (
          <p role="alert" className="text-sm text-destructive">
            {t("profile.commentFailed")}
          </p>
        ) : null}
      </form>

      {comments.isPending || timeline.isPending || emails.isPending ? (
        <Skeleton className="h-32 w-full" />
      ) : items.length === 0 ? (
        <p className="text-sm text-muted-foreground">
          {t("profile.noActivity")}
        </p>
      ) : (
        <ol className="flex flex-col gap-4">
          {items.map((item) =>
            item.kind === "comment" ? (
              <CommentItem
                key={`c-${item.comment.id}`}
                comment={item.comment}
                team={profile.team}
              />
            ) : item.kind === "email" ? (
              <EmailItem
                key={`m-${item.email.id}`}
                email={item.email}
                canManage={profile.can_manage}
                busy={act.isPending}
                onRetry={() =>
                  act.mutate({ id: item.email.id, action: "retry" })
                }
                onCancel={() =>
                  act.mutate({ id: item.email.id, action: "cancel" })
                }
              />
            ) : (
              <EventItem
                key={`e-${item.event.id}`}
                event={item.event}
                profile={profile}
              />
            )
          )}
        </ol>
      )}
    </div>
  )
}

/** A comment, with its @mentions set apart so the eye finds them. */
function CommentItem({
  comment,
  team,
}: {
  comment: CandidateComment
  team: Teammate[]
}) {
  const { i18n } = useTranslation()
  const names = team
    .map((person) => `@${person.full_name}`)
    .sort((a, b) => b.length - a.length)
  const pattern = names.length
    ? new RegExp(
        `(${names.map((name) => name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|")})`
      )
    : null
  const parts = pattern ? comment.body.split(pattern) : [comment.body]

  return (
    <li className="flex gap-3">
      <PersonAvatar name={comment.author_name} className="mt-0.5" />
      <div className="flex min-w-0 flex-1 flex-col gap-1 rounded-lg border bg-card px-3.5 py-2.5">
        <p className="flex items-baseline justify-between gap-3 text-xs">
          <span className="font-medium">{comment.author_name}</span>
          <time dateTime={comment.created_at} className="text-faint-foreground">
            {relativeTime(comment.created_at, i18n.language)}
          </time>
        </p>
        <p className="text-sm leading-relaxed break-words whitespace-pre-line">
          {parts.map((part, index) =>
            names.includes(part) ? (
              <span key={index} className="font-medium text-foreground">
                {part}
              </span>
            ) : (
              <span key={index}>{part}</span>
            )
          )}
        </p>
      </div>
    </li>
  )
}

function EventItem({
  event,
  profile,
}: {
  event: TimelineEvent
  profile: Profile
}) {
  const { t, i18n } = useTranslation()
  const stageLabel = useStageLabel()
  const payload = (event.payload ?? {}) as {
    to?: Stage
    job_title?: string
    interviewers?: string[]
    subject?: string
    title?: string
    starts_at?: string
  }
  const actor = event.actor_name || t("audit.system")
  const otherJob = event.entity_id !== String(profile.id)

  const [Icon, text] = describe()

  function describe(): [typeof InboxIcon, string] {
    const stage = payload.to ? stageLabel(payload.to) : ""
    switch (event.type) {
      case "application.submitted":
        return [
          InboxIcon,
          t("profile.events.submitted", { job: event.entity_label }),
        ]
      case "application.stage_changed":
        return [
          ArrowRightIcon,
          otherJob
            ? t("profile.events.movedIn", {
                actor,
                stage,
                job: payload.job_title,
              })
            : t("profile.events.moved", { actor, stage }),
        ]
      case "application.withdrawn":
        return [
          UndoIcon,
          t("profile.events.withdrew", { job: payload.job_title }),
        ]
      case "email.sent":
        return [
          MailIcon,
          t("profile.events.emailed", { actor, subject: payload.subject }),
        ]
      case "interview.requested":
        return [
          CalendarPlusIcon,
          t("profile.events.interviewRequested", {
            actor,
            title: payload.title,
          }),
        ]
      case "interview.scheduled":
      case "interview.rescheduled":
        return [
          CalendarCheckIcon,
          t("profile.events.interviewScheduled", {
            actor,
            title: payload.title,
            when: payload.starts_at
              ? new Intl.DateTimeFormat(i18n.language, {
                  dateStyle: "medium",
                  timeStyle: "short",
                }).format(new Date(payload.starts_at))
              : "",
          }),
        ]
      case "interview.cancelled":
        return [
          CalendarXIcon,
          t("profile.events.interviewCancelled", {
            actor,
            title: payload.title,
          }),
        ]
      default:
        return [
          UsersIcon,
          t("profile.events.assigned", {
            actor,
            names: (payload.interviewers ?? []).join(", "),
          }),
        ]
    }
  }

  return (
    <li className="flex items-start gap-3 pl-1 text-sm text-muted-foreground">
      <span className="grid size-5 shrink-0 place-items-center">
        <Icon aria-hidden="true" className="size-3.5" />
      </span>
      <span className="flex-1">{text}</span>
      <time
        dateTime={event.occurred_at}
        className="shrink-0 text-xs text-faint-foreground"
      >
        {relativeTime(event.occurred_at, i18n.language)}
      </time>
    </li>
  )
}

const RESUME_VIEWS = ["text", "document"] as const
type ResumeView = (typeof RESUME_VIEWS)[number]

/** The résumé: the text the screening read from it, or the original file. */
function ResumeViewer({
  profile,
  highlight,
  onClearHighlight,
}: {
  profile: Profile
  highlight: Highlight | null
  onClearHighlight: () => void
}) {
  const { t } = useTranslation()
  const [view, setView] = useState<ResumeView>("text")
  const resume = profile.resume
  // Evidence is highlighted in the text, so that's the view it opens in.
  const [shown, setShown] = useState(highlight)
  if (highlight !== shown) {
    setShown(highlight)
    if (highlight) setView("text")
  }

  async function download() {
    window.location.assign(await resumeUrl(profile.id, false))
  }

  if (!resume) {
    return (
      <p className="text-sm text-muted-foreground">
        {t("profile.resume.none")}
      </p>
    )
  }
  const isPdf = resume.format === "pdf"
  if (profile.blind) {
    // The file says who they are: only the text, with that data hidden, until a reveal.
    return (
      <ResumeTextView
        applicationId={profile.id}
        canManage={profile.can_manage}
        highlight={highlight}
        onClearHighlight={onClearHighlight}
      />
    )
  }
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <ToggleGroup
          value={[view]}
          onValueChange={(next) => {
            const chosen = next[0] as ResumeView | undefined
            if (chosen) setView(chosen)
          }}
          aria-label={t("profile.resume.view")}
          variant="outline"
          size="sm"
          spacing={0}
        >
          {RESUME_VIEWS.map((option) => (
            <ToggleGroupItem
              key={option}
              value={option}
              className="h-8 px-2.5 text-xs text-muted-foreground data-pressed:bg-secondary data-pressed:text-foreground"
            >
              {option === "text"
                ? t("profile.resume.textView")
                : t("profile.resume.documentView")}
            </ToggleGroupItem>
          ))}
        </ToggleGroup>
        <div className="flex min-w-0 items-center gap-3">
          <span className="truncate text-sm text-muted-foreground">
            {resume.filename}
          </span>
          <Button variant="outline" size="sm" onClick={() => void download()}>
            <DownloadIcon data-icon="inline-start" aria-hidden="true" />
            {t("profile.resume.download")}
          </Button>
        </div>
      </div>
      {view === "text" ? (
        <ResumeTextView
          applicationId={profile.id}
          canManage={profile.can_manage}
          onShowDocument={isPdf ? () => setView("document") : undefined}
          highlight={highlight}
          onClearHighlight={onClearHighlight}
        />
      ) : isPdf ? (
        <PdfPreview profile={profile} />
      ) : (
        <p className="rounded-lg border border-dashed px-4 py-6 text-center text-sm text-muted-foreground">
          {t("profile.resume.wordNoPreview")}
        </p>
      )}
    </div>
  )
}

/** The PDF in the browser's own viewer. The file comes straight from storage. */
function PdfPreview({ profile }: { profile: Profile }) {
  const { t } = useTranslation()
  const [src, setSrc] = useState<string | null>(null)
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    let objectUrl: string | null = null
    let cancelled = false
    // A blob URL is same-origin, so the browser's PDF viewer can frame it.
    resumeUrl(profile.id, true)
      .then((url) => fetch(url))
      .then((response) => {
        if (!response.ok) throw new Error(`HTTP ${response.status}`)
        return response.blob()
      })
      .then((blob) => {
        if (cancelled) return
        objectUrl = URL.createObjectURL(
          new Blob([blob], { type: "application/pdf" })
        )
        setSrc(objectUrl)
      })
      .catch(() => !cancelled && setFailed(true))
    return () => {
      cancelled = true
      if (objectUrl) URL.revokeObjectURL(objectUrl)
    }
  }, [profile.id])

  if (failed) {
    return (
      <p role="alert" className="text-sm text-destructive">
        {t("profile.resume.loadError")}
      </p>
    )
  }
  return src ? (
    <iframe
      src={src}
      title={t("profile.resume.title", { name: profile.candidate.full_name })}
      className="h-[70vh] w-full rounded-lg border bg-white"
    />
  ) : (
    <Skeleton className="h-[70vh] w-full" />
  )
}

function OtherApplications({ profile }: { profile: Profile }) {
  const { t, i18n } = useTranslation()
  const stageLabel = useStageLabel()
  if (profile.other_applications.length === 0) {
    return (
      <p className="text-sm text-muted-foreground">
        {t("profile.noOtherApplications")}
      </p>
    )
  }
  return (
    <section className="flex flex-col gap-2">
      <h3 className="font-sans text-sm font-medium">
        {t("profile.otherApplications")}
      </h3>
      <ul className="divide-y rounded-lg border">
        {profile.other_applications.map((other) => (
          <li
            key={other.id}
            className="flex flex-wrap items-center gap-x-4 gap-y-1 px-4 py-3"
          >
            <Link
              to={`/jobs/${other.job.id}/candidates/${other.id}`}
              className="min-w-0 flex-1 truncate text-sm font-medium underline-offset-4 hover:underline"
            >
              {other.job.title}
            </Link>
            <span className="text-sm text-muted-foreground">
              {stageLabel(other.stage)}
            </span>
            <JobStatusBadge status={other.job.status} />
            <span className="text-xs text-faint-foreground">
              {relativeTime(other.created_at, i18n.language)}
            </span>
          </li>
        ))}
      </ul>
    </section>
  )
}

function ProfileSkeleton() {
  const { t } = useTranslation()
  return (
    <div
      role="status"
      aria-label={t("app.loading")}
      className="flex flex-col gap-4"
    >
      <div className="flex items-center gap-3">
        <Skeleton className="size-11 rounded-full" />
        <div className="flex flex-col gap-2">
          <Skeleton className="h-6 w-48" />
          <Skeleton className="h-3.5 w-56" />
        </div>
      </div>
      <Skeleton className="h-16 w-full" />
      <Skeleton className="h-64 w-full" />
    </div>
  )
}

/**
 * Blind review: who they are stays hidden from everyone on the job. Revealing
 * them is a decision with a reason, and it's recorded.
 */
function BlindNotice({ profile }: { profile: Profile }) {
  const { t } = useTranslation()
  const { session } = useSession()
  const companyId = session?.company.id ?? ""
  const queryClient = useQueryClient()
  const [open, setOpen] = useState(false)
  const [reason, setReason] = useState("")
  const reasonId = useId()
  const reveal = useMutation({
    mutationFn: () => revealCandidate(profile.id, reason.trim()),
    onSuccess: () => {
      setOpen(false)
      // Everything about them comes back named: the profile, the résumé, the board.
      void queryClient.invalidateQueries({
        queryKey: ["applications", companyId],
      })
    },
  })

  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-muted-foreground">
      <span className="flex items-center gap-1.5">
        <EyeOffIcon aria-hidden="true" className="size-4" />
        {t("blind.notice")}
      </span>
      {profile.can_manage ? (
        <Button variant="outline" size="xs" onClick={() => setOpen(true)}>
          <EyeIcon data-icon="inline-start" aria-hidden="true" />
          {t("blind.reveal")}
        </Button>
      ) : null}
      <AlertDialog open={open} onOpenChange={setOpen}>
        <AlertDialogContent>
          <form
            className="flex flex-col gap-4"
            onSubmit={(event) => {
              event.preventDefault()
              if (reason.trim()) reveal.mutate()
            }}
          >
            <AlertDialogHeader>
              <AlertDialogTitle>
                {t("blind.revealTitle", {
                  name: t("blind.alias", { code: profile.alias }),
                })}
              </AlertDialogTitle>
              <AlertDialogDescription>
                {t("blind.revealDescription")}
              </AlertDialogDescription>
            </AlertDialogHeader>
            <div className="flex flex-col gap-1.5">
              <label htmlFor={reasonId} className="text-sm font-medium">
                {t("blind.reason")}
              </label>
              <Textarea
                id={reasonId}
                name="reason"
                value={reason}
                onChange={(event) => setReason(event.target.value)}
                rows={2}
                maxLength={1000}
                required
                autoFocus
              />
            </div>
            {reveal.isError ? (
              <p role="alert" className="text-sm text-destructive">
                {errorMessage(t, reveal.error)}
              </p>
            ) : null}
            <AlertDialogFooter>
              <AlertDialogCancel type="button">
                {t("blind.cancel")}
              </AlertDialogCancel>
              <Button
                type="submit"
                disabled={reveal.isPending || !reason.trim()}
              >
                {t("blind.revealConfirm")}
              </Button>
            </AlertDialogFooter>
          </form>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  )
}
