import { createBrowserRouter } from "react-router"

import { AppShell } from "@/components/app-shell"
import { AuthLayout } from "@/components/auth-layout"
import { CareersLayout } from "@/components/careers-layout"
import { ProfileSheet } from "@/components/profile/profile-sheet"
import { GuestOnly, RequireAuth } from "@/components/route-guards"
import { SettingsIndex, SettingsLayout } from "@/components/settings-layout"
import { AcceptInvitationPage } from "@/pages/accept-invitation-page"
import { ApplicationPage } from "@/pages/application-page"
import { AuditPage } from "@/pages/audit-page"
import { AvailabilityPage } from "@/pages/availability-page"
import { AnalyticsPage } from "@/pages/analytics-page"
import { CalibrationPage } from "@/pages/calibration-page"
import { DataRequestConfirmPage } from "@/pages/data-request-confirm-page"
import { AnswersPage } from "@/pages/answers-page"
import { CareersPage } from "@/pages/careers-page"
import { DictionaryPage } from "@/pages/dictionary-page"
import { EmailsPage } from "@/pages/emails-page"
import { CheckEmailPage } from "@/pages/check-email-page"
import { ForgotPasswordPage } from "@/pages/forgot-password-page"
import { HomePage } from "@/pages/home-page"
import { ClipPage } from "@/pages/clip-page"
import { JobAnswersPage } from "@/pages/job-answers-page"
import { JobCandidatesPage } from "@/pages/job-candidates-page"
import { JobEditorPage } from "@/pages/job-editor-page"
import { JobsPage } from "@/pages/jobs-page"
import { LoginPage } from "@/pages/login-page"
import { NotFoundPage } from "@/pages/not-found-page"
import { PipelinePage } from "@/pages/pipeline-page"
import { PrivacyPage } from "@/pages/privacy-page"
import { PortalPage } from "@/pages/portal-page"
import { PrivacyNoticePage } from "@/pages/privacy-notice-page"
import { PublicJobPage } from "@/pages/public-job-page"
import { ResetPasswordPage } from "@/pages/reset-password-page"
import { SignupPage } from "@/pages/signup-page"
import { TeamPage } from "@/pages/team-page"
import { JobTernaPage, SharedTernaPage } from "@/pages/terna-page"
import { VerifyEmailPage } from "@/pages/verify-email-page"

export const router = createBrowserRouter([
  {
    element: <RequireAuth />,
    children: [
      {
        element: <AppShell />,
        children: [
          { index: true, element: <HomePage /> },
          { path: "jobs", element: <JobsPage /> },
          { path: "jobs/new", element: <JobEditorPage /> },
          { path: "jobs/:jobId", element: <JobEditorPage /> },
          {
            path: "jobs/:jobId/candidates",
            element: <JobCandidatesPage />,
            children: [{ path: ":applicationId", element: <ProfileSheet /> }],
          },
          {
            path: "jobs/:jobId/answers",
            element: <JobAnswersPage />,
            children: [{ path: ":applicationId", element: <ProfileSheet /> }],
          },
          { path: "jobs/:jobId/terna", element: <JobTernaPage /> },
          { path: "clips/:token", element: <ClipPage /> },
          { path: "terna/:token", element: <SharedTernaPage /> },
          { path: "applications/:applicationId", element: <ApplicationPage /> },
          { path: "settings", element: <SettingsIndex /> },
          {
            // The company's settings share one sidebar entry and a row of tabs.
            element: <SettingsLayout />,
            children: [
              { path: "team", element: <TeamPage /> },
              { path: "settings/pipeline", element: <PipelinePage /> },
              { path: "settings/audit", element: <AuditPage /> },
              { path: "settings/privacy", element: <PrivacyPage /> },
              { path: "settings/emails", element: <EmailsPage /> },
              { path: "settings/synonyms", element: <DictionaryPage /> },
            ],
          },
          { path: "availability", element: <AvailabilityPage /> },
          { path: "calibration", element: <CalibrationPage /> },
          { path: "analytics", element: <AnalyticsPage /> },
        ],
      },
    ],
  },
  // A candidate answering the job's questions, from their private link.
  { path: "answers/:token", element: <AnswersPage /> },
  // A candidate following their applications, from their private link.
  { path: "portal/:token", element: <PortalPage /> },
  // Confirming a request about one's data, from the link in the email.
  { path: "data-requests/:token", element: <DataRequestConfirmPage /> },
  {
    // Public: no session needed, and none is restored.
    path: "careers/:slug",
    element: <CareersLayout />,
    children: [
      { index: true, element: <CareersPage /> },
      { path: "jobs/:jobId", element: <PublicJobPage /> },
      { path: "privacy", element: <PrivacyNoticePage /> },
    ],
  },
  {
    element: <AuthLayout />,
    children: [
      {
        element: <GuestOnly />,
        children: [
          { path: "login", element: <LoginPage /> },
          { path: "signup", element: <SignupPage /> },
          { path: "forgot-password", element: <ForgotPasswordPage /> },
        ],
      },
      // Opened from email links, signed in or not.
      { path: "check-email", element: <CheckEmailPage /> },
      { path: "verify-email", element: <VerifyEmailPage /> },
      { path: "reset-password", element: <ResetPasswordPage /> },
      { path: "invitations/accept", element: <AcceptInvitationPage /> },
      { path: "*", element: <NotFoundPage /> },
    ],
  },
])
