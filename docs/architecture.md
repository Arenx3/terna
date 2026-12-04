# Architecture

This document describes the target architecture. It evolves with the code. Significant decisions are recorded in [architecture decision records](adr/).

## Services

Everything runs from a single `docker compose up`.

| Service | Role |
|---|---|
| `nginx` | Reverse proxy and static frontend. Upgrades WebSocket connections. |
| `backend` | Django on ASGI: REST API and WebSockets (Django Channels). |
| `worker-default` | Email, notifications, outbox dispatch, alerts, retention purges. |
| `worker-media` | FFmpeg: adaptive HLS, thumbnails, audio extraction. |
| `worker-ml` | Résumé parsing, embeddings and transcription. Runs one task at a time because of memory use. |
| `beat` | Scheduled tasks: retention, reminders, response alerts, recovery of stuck jobs. |
| `postgres` | PostgreSQL 16 with `pgvector`. Row-level security on all tenant data. |
| `redis` | Celery broker, Channels layer and cache, each in its own logical database. |
| `storage` | RustFS, S3-compatible object storage for résumés, recordings and HLS output. |
| `mailpit` | Local inbox that catches all outgoing email. |
| `secrets-init` | Generates secrets on first start, so no configuration is required. |
| `bootstrap` | One-shot, as the database owner: creates the unprivileged app role, applies migrations (which enable row-level security) and creates the storage bucket before the API and workers start. |

Each worker consumes its own queue. A long transcription never delays an email or an upload.

## Main flows

### Application and screening

1. The candidate requests an upload URL, then uploads the résumé straight to storage. The file never passes through Django.
2. The application is created. An outbox event, `application.submitted`, is written in the same transaction.
3. `worker-ml` extracts the text, splits it into passages tagged with section and page, and redacts personal data: rules for contact details, IDs (CURP, RFC, NSS), age, birth date, marital status, gender, nationality and address; the candidate's own name in any form; and a small local entity recognizer whose findings are only kept where context confirms them. Each passage keeps its original for the people who can open the profile, plus a redacted copy.
4. It computes an embedding for each passage and matches the passages against each requirement: keywords with Spanish and English synonyms, meaning (a local multilingual model over `pgvector`), and rules for years of experience and language levels. Everything that feeds a model reads passages through `screening.analysis`, which only hands out the redacted copy. See [ADR 0003](adr/0003-explainable-requirement-matching.md).
5. Each requirement's verdict is saved with the signals behind it and the exact spans of the résumé that prove it. `screening.completed` updates the kanban card and the open profile live over WebSockets.
6. When the job's requirements or the company's synonyms change, its candidates are screened again.
7. Admins and recruiters can correct any verdict, with a required reason. The correction replaces Terna's suggestion in the summary and on the board, keeps the suggestion beside it, survives later screenings while the requirement keeps its text, and goes to the audit log (`screening.overridden`). `manage.py export_screening_cases` turns the corrections into labeled cases, redacted and without the reasons, for measuring the matching.

### Async screening answer

0. Each job has its own questions, and each question says which formats it takes (text, audio, video), the preparation time, the length limit and the number of attempts. A recruiter invites a candidate, or a stage that invites to answer does it when they enter. The candidate gets a private link by email, valid for 7 days. Only the hash of its token is stored. A `SECURITY DEFINER` function finds the request's company from that hash, because the candidate has no account and no active company. The API enforces the formats.
1. The browser records with `MediaRecorder` and keeps the take in IndexedDB until it's saved, so a reload doesn't cost a take. It uploads straight to storage in 5 MB parts (S3 multipart) with presigned part URLs. Django asks storage which parts arrived, so after a dropped connection or a reload the upload resumes from the last confirmed part. Keeping the answer joins the parts, then checks the real size and the first bytes (WebM, Ogg or MP4). An hourly task aborts uploads whose 12-hour ticket expired, so abandoned parts are gone within the day.
2. `worker-media` probes the real length (browsers' WebM files don't state it) and refuses recordings longer than the question allows. Video becomes HLS in 360p and 720p (H.264 and AAC, 6-second segments, one decode for both sizes) with a thumbnail. Voice becomes AAC, because Safari doesn't play every browser's WebM or Ogg. Both get mono 16 kHz FLAC for the transcription. Each answer moves through `pending`, `processing`, `ready` or `failed` with a reason. Runs are idempotent: outputs land next to the recording, and a run whose answer got a new take meanwhile throws its work away. A periodic task picks up lost or stalled runs. The player gets its playlists from a signed URL without a login, because Safari's native player can't send one. The playlist signs each segment straight to storage.
3. `worker-ml` transcribes the 16 kHz audio with `faster-whisper` (`small` by default, int8 on the CPU, greedy decoding). It produces segments and word-level timestamps with their confidence, and detects the language. Spanish or English win when Whisper hesitates. Before any AI reads the transcript, it goes through the same redaction as a résumé. In a blind review, the team only sees the redacted text. The model downloads once into the `/models` volume and runs offline after that. Hugging Face and ONNX Runtime telemetry are off. `manage.py evaluate_transcription` checks Spanish and English samples and the speed (2 minutes of speech in under 2 minutes) with the real model, in CI with `tiny`.
4. Transcript segments are indexed for search from their redacted text only, so a search finds what was said about a topic, never who said it. Postgres full-text search uses the configuration of the answer's language (Spanish, English, or `simple`), and `worker-ml` embeds each segment with the same multilingual model as the résumé matching. Clips are stretches of 1 s to 3 min shared through a signed link that expires in 1, 7 or 30 days. Opening one needs the same access as the candidate's profile; a clip from another company, or whose answer was re-recorded, is not found. Creating and opening a clip are `clip.created` and `clip.viewed` in the audit log.

### Blind review

A job can be reviewed blind: the team judges the evidence, not who the person is.

- Hidden on the way out of the API, never only in the browser: board, profile, timeline, comments, notifications, emails, audit log and live board updates show "Candidatura #A7F3" (an alias derived from the application id and the secret key), with no name, contact data or résumé file name.
- The résumé comes as text only. Personal data and schools are blanked out, and the text keeps its length, so evidence still highlights the right words. The file itself waits for a reveal.
- Free text the team wrote (comments, emails) has the candidate's name, email address and phone number replaced. Emails still reach the candidate by name: variables are filled in on sending.
- Revealing a candidate needs a reason, applies to the whole team, and goes to the audit log (`candidate.revealed`). Turning blind review on or off is recorded too (`job.blind_review_changed`).

## Multi-tenancy

Decision record: [ADR-0001](adr/0001-multi-tenancy-with-row-level-security.md).

- Every row of customer data carries a `company_id`. All tenants share one schema. Models with customer data subclass `TenantModel`.
- PostgreSQL row-level security policies compare that column to `app_current_company()`, which reads `app.company_id`. This setting is applied with `SET LOCAL` inside each request transaction (`ATOMIC_REQUESTS`) and each Celery task (`@tenant_task`). With no company set, queries return no rows.
- The API takes the company from the `company_id` claim of the access token (`TenantScopedMixin`). Switching company means a new token.
- Django connects as `terna_app`: no superuser, no `BYPASSRLS`, owns no table. Tables use `FORCE ROW LEVEL SECURITY`, so even an owner would not bypass the policies. Only the bootstrap service, which runs migrations, uses the owner role.
- Every `migrate` applies the policies to new tenant tables automatically. A test fails if a table is neither tenant-scoped nor declared global.
- Django querysets also filter by company, in SQL, as defense in depth.
- Isolation is tested through the API and with raw SQL, and the whole test suite runs as the app role.

## Events and audit

- **Transactional outbox:** domain events are written in the same transaction as the change they describe. A dispatcher then delivers them to the audit log, notifications, analytics and real-time updates. A rolled-back change emits nothing, and a committed change is never lost. See [ADR 0002](adr/0002-transactional-outbox.md).
- **Append-only audit log:** a database trigger rejects `UPDATE` and `DELETE` on audit rows. Recruiter overrides, stage moves, blind-mode reveals and data access are all recorded.

## Real time

Django Channels with the Redis channel layer. Each company and each job has its own group, carrying:
- pipeline moves
- who is viewing a candidate (presence)
- comments and mentions
- processing progress

## Search

- PostgreSQL full-text search, with English and Spanish configurations, for keywords (GIN index). Results open the answer at the second the first searched word was said, from Whisper's word timestamps.
- `pgvector` for meaning: cosine distance over one job's segments, few enough to compare without an approximate index. The API never loads the model: a new query is embedded once by `worker-ml` and cached for a day, so the first response carries the keyword matches and `meaning: "pending"`, and the next one adds matches by meaning above a calibrated similarity.
- Blind review and role permissions apply to results: only applications the caller may see, with the candidate shown as a code and the text scrubbed.
- No separate search engine: one less service to run.

## Interviews

- Each person on the team keeps weekly hours in their own time zone, plus time off.
- The recruiter asks for an interview with a panel, a length and a range of dates. The candidate picks the time from their portal, among the times the whole panel is free: their weekly hours, minus time off and other interviews they hold, starting at least 12 hours ahead, every half hour.
- Booking holds the time on every interviewer's calendar at once. A Postgres exclusion constraint (`btree_gist`, `tstzrange` overlap) refuses two holds of the same person that overlap, so two candidates booking the same time at the same moment can't both get it; the second is told to pick another.
- Each change goes out as an iCalendar invitation (RFC 5545), in UTC, with the interview's id as UID: a new time is the same event with a higher `SEQUENCE`, a cancellation is the same event cancelled. The candidate's comes with their email; the panel's is sent by the default worker. No calendar account is needed; Google or Microsoft calendars can come later as optional providers.
- A reminder goes to the candidate a day before.

## Scorecards

- Each job lists the competencies its interviews judge, with what to look for. A scorecard copies them when it starts, so it still reads as written after they change.
- Every competency gets a score from 1 to 4 and the evidence for it in writing, plus an overall recommendation. A draft saves as it's written; it can be sent once the interview has happened.
- Independence is enforced by the API: someone on an interview's panel who hasn't sent their scorecard for it reads no one else's scorecards on that candidate, through any endpoint. Drafts are never shown to anyone but their author, and events carry no scores.
- A sent scorecard is closed. A correction needs a reason, and the version it replaces stays in its history.
- The board card shows how many scorecards held interviews expect and how many came in, live. A day after an interview, whoever still owes one gets a notification.
- **Calibration** compares each interviewer with the rest of the panel: for every score they sent, the consensus is the mean of what the others sent for that candidate and competency. Their deviation is the mean difference, with a 95% interval, overall and per competency. It shows from 5 candidates in common, lists every score behind it, and never adjusts one. Admins and recruiters see the whole team; everyone else, only themselves.

## The terna

- A job's terna holds up to three finalists, in order, each with the recruiter's note and up to three of their clips. Admins and recruiters build it from the candidate's profile or from the terna page.
- The finalists are compared side by side on what the rest of Terna already shows, and never on a score alone: each requirement with its verdict and the résumé lines behind it (or who corrected it and why), each competency with the panel's average, its range and every score with its written reason, and the chosen clips with what was said in them. Scorecard independence holds here too: whoever still owes a scorecard for a finalist reads none of the others'.
- Sharing makes a signed link (company and terna, `django.core.signing`) that lasts 1, 7 or 30 days; sharing again moves the expiry. Like a clip, it opens only for someone in that company who may see the job: its admins and recruiters, and its hiring manager, who is notified. The hiring manager sees the terna only while a link is valid, and the decision for good once taken. An expired link answers `410`, one from another company `404`.
- Deciding is one transaction: the chosen finalist moves to hired, and everyone else still in the process moves to rejected (*another candidate was chosen*). The request must name each of them, either to get the closing email or to be closed without one; anyone left out refuses the decision. The closing email starts from the company's rejection template in each person's language, is edited once, filled in per person and scheduled. Events `shortlist.shared` and `shortlist.decided` carry who was put forward and how many were closed each way.
- The page prints on light paper with the workspace around it hidden.

## Analytics

- Figures come from tables a worker keeps, never from the operational tables on each visit. An outbox consumer projects the events that move a candidate into `ApplicationFact` (source, when they applied, the furthest stage reached, the outcome, the candidate's and the team's last move), `StageVisit` (each stretch in a stage) and `QuestionAsk` (each question put to a candidate, in the formats it allowed, and how it was answered). Every update is idempotent, so a redelivered event changes nothing, and only the latest stage move decides an outcome even if an older one arrives late. `manage.py rebuild_analytics` replays the audit log into fresh tables; the bootstrap runs it once for history from before analytics existed.
- Definitions, for a period and optionally one job: applications received in it; time to hire for hires in it (median and p75, PostgreSQL's `percentile_cont`); the funnel as how many of the period's applications reached each stage or a later one, and the share of the previous stage's; time in each stage from the visits that ended in it; results by source; and, per answer format, the share answered of the questions that allowed it.
- Sources: the careers page by default, or the tag of the link someone applied from (`?source=` or `utm_source`), mapped to known boards (LinkedIn, Indeed, OCC Mundial, Computrabajo, referrals) or *other*. Free text is never stored as typed.
- A candidate whose last move was theirs (applying, sending answers) and who hasn't heard from the team (a move, an email, an invitation, an interview) for longer than the company's limit is flagged. An hourly task tells admins and recruiters once per wait, as a notification, and the page lists them longest first. Admins set the limit; 0 turns it off.
- Charts follow one method: a single ink, thin bars from one baseline, values printed beside the marks, a hover readout, and the same figures as a data table, which screen readers always get and anyone can switch to.

## Retention and privacy

- Each company sets how many months after an application closes its personal data is kept (12 by default), and separately for the person hired (kept by default: their file lives with the employer). Admins are told a configurable number of days ahead (7 by default), with a notification and a list of what's coming; nothing is purged that they weren't told about that long before. An application can be kept for a legal reason, recorded with who and why; released, it's announced again before any purge.
- A daily `beat` task purges, one application at a time and in an order a crash can't turn into orphans: first its objects in storage (the résumé, every recording and what was made from it: HLS, thumbnails, audio), then, in one transaction, its rows (cascading to résumé text and embeddings, answers, transcripts, clips, interviews, scorecards, emails, comments, notifications, consent records) and the candidate if nothing else of theirs is left. If that transaction fails, the rows still name every object, so the next run deletes them again (deleting what's gone is a no-op) and finishes.
- What stays is anonymous: the analytics record of the application (source, dates, how far it got) and a ledger entry (which job, when it closed, when it was purged). Analytics read the same figures before and after, and a rebuild from the audit log keeps the purged records as they are.
- The audit log stays append-only. Its trigger lets one change through: a redaction, declared for the transaction, that keeps every fact of an event (type, entity, actor id, times) and only blanks the label, a candidate actor's name and the payload's free text (ids, stages, codes and counts stay). Deleting a row is impossible for every role. The purge emits `privacy.purged` with counts only.
- **Data requests (ARCO, GDPR).** A person asks from their portal for access, rectification, erasure (cancellation) or objection, and confirms from the email we send; the request counts from the confirmation. Its deadlines are both laws': 20 business days under the LFPDPPP (weekends skipped; public holidays aren't tracked) and one month under the GDPR, the earlier one shown and alerted on five days ahead, once. Admins answer from an inbox: access runs a worker that builds a ZIP (`data.json` with everything Terna keeps about the person in that company, inside its row-level security, plus their résumés and recordings) behind a signed link that lasts seven days, after which the file is deleted; rectification edits their record; erasure runs, in a worker, the same purge as retention for every application of theirs and then the person, and is refused while any of it is on legal hold. What stays is the request itself, without the person: what was asked, when, the deadlines, who answered and how. Emails about a request take the address with them, so the last one still reaches someone whose data is gone. Events `data_request.received`, `.resolved`, `.rejected` and `.due_soon` name the request by its reference, never the person.
- The privacy notice is the company's own and versioned: each published version is final, the careers page shows the current one, the apply form asks for it, and each consent records the version accepted. Until a company publishes one, candidates read Terna's default.

## Local AI

| Task | Tool | Notes |
|---|---|---|
| Text extraction | PDF and DOCX parsers | Scanned PDFs without text are flagged for manual review |
| Personal data redaction | Rules plus entity recognition | Runs before any embedding is computed |
| Matching | `paraphrase-multilingual-MiniLM-L12-v2` (`sentence-transformers`, CPU), synonyms and rules | Works across Spanish and English. Pinned revision, only in the ml image |
| Transcription | `faster-whisper` on CPU | Model size configurable. CI uses the smallest model. |

Models are downloaded once into a dedicated volume. No external API is called. Terna never analyzes faces, tone of voice or expressions.

## Authentication and access

- **Team members:** sign in with email. The access token lives 10 minutes, only in memory, and carries the active company (`company_id`), which scopes every request. The refresh token lives in an `httpOnly`, `SameSite=Strict` cookie restricted to `/api/auth/`, so JavaScript never reads it and other sites never send it. Each refresh rotates it and revokes the old one, and checks the membership again.
- **Sign-up** creates the company, its first admin and their membership in one transaction, then sends a verification link. Login requires a verified address.
- **No account discovery:** sign-up, resending verification and password reset answer the same whether or not the address has an account. A sign-up with a taken address emails its owner instead. Unknown addresses still cost a password hash, so timing reveals nothing either.
- **Rate limits** per client IP and per target address on every authentication endpoint.
- **Emails** (verification, recovery) are sent by the default worker, in the person's language, with links signed at send time. Recovery links expire in 2 hours and work once.
- **People are global** (`accounts_user`): one person can belong to several companies. Memberships are tenant data under row-level security; at login, when no company is active yet, a `SECURITY DEFINER` function lists one person's own memberships.
- **Roles per company:** admin, recruiter, hiring manager, interviewer. The role is read from the membership on every request, never trusted from the token, so removing someone or changing their role takes effect immediately. Only admins invite, change roles or remove members, and every company keeps at least one admin: changes lock the company's admin memberships first, so two simultaneous demotions cannot both succeed.
- **Invitations** are tenant data. Only a hash of the link token is stored; links expire after 7 days and work once. Accepting creates the account if needed (already verified: the link proves the address) or joins an existing one, which must be signed in as the invited address.
- **Several companies per person:** switching issues new tokens for the other company, after checking the membership, and revokes the previous refresh token. The app then drops every cached query, so nothing from the previous company stays on screen.
- **Candidates:** no account. A signed link opens their portal: every application of theirs at that company, told as four public steps (received, in review, interviews, finished), never stage names, notes, scores or who reviewed. It lasts 30 days and stops working if their address changes. A new one can be asked for from the careers page or from an expired link, and the answer never says whether an address applied. In emails, the worker writes the link in as each one goes out, so the copy the team reads never holds it. A rejection shows in the portal once its message is sent, not before. Links to answer questions are one per application, with their own deadline.
- **Shared clips and Terna views:** signed, expiring links that are never indexed.

## Security

- Upload validation by content type, not file extension, with size limits. Résumé parsing runs in a worker, never in the request path.
- Short-lived presigned URLs for all stored files.
- Rate limits on authentication and public endpoints.
- No hardcoded credentials. Development defaults are safe and documented.

## Data model

| Area | Entities |
|---|---|
| Identity | `Company`, `User`, `Membership`, `Invitation` |
| Jobs | `Job`, `Requirement`, `PipelineStage`, `QuestionSet`, `Question` |
| Candidates | `Candidate` (unique per company by email), `Application` |
| Screening | `Resume`, `ResumePassage` (text, redacted text, page, embedding), `Screening` (counts per application), `RequirementMatch` (verdict, signals, evidence), `RequirementVector`, `Synonym`, `VerdictOverride` (a person's verdict, reason, suggestion at the time) |
| Async answers | `Answer` (text, voice or video), `TranscriptSegment`, `Clip` |
| Decision | `Schedule`, `TimeOff`, `Interview`, `PanelSeat`, `Scorecard`, `Shortlist`, `Finalist` |
| Collaboration | `Comment`, `Notification` |
| Analytics | `ApplicationFact`, `StageVisit`, `QuestionAsk` (projections, rebuilt from the audit log) |
| Platform | `OutboxEvent`, `AuditEvent`, `EmailTemplate` |
| Privacy | `ConsentRecord`, `RetentionPolicy`, `PrivacyNotice` (versioned), `PurgedApplication` (anonymous ledger), `DataRequest` (kept without the person once erased) |

## Planned decision records

- PostgreSQL for search instead of a dedicated search engine
- Local, deterministic AI only
- Separate task queues per workload
