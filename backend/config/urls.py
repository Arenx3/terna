from django.db import transaction
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

from accounts.team_urls import public_urlpatterns as invitation_urls
from accounts.team_views import CurrentCompanyView
from answers import team_views as answer_team_views
from answers import views as answer_views
from candidates import profile
from candidates.views import JobApplicationsView, MoveApplicationView
from core.views import HealthView, liveness
from events.views import AuditLogView
from messaging import views as messaging_views
from screening import views as screening_views

# These never touch tenant data. Outside ATOMIC_REQUESTS they open no transaction,
# so liveness and readiness keep answering (200 and 503) while the database is down.
no_transaction = transaction.non_atomic_requests

urlpatterns = [
    path("healthz", no_transaction(liveness), name="liveness"),
    path("api/health/", no_transaction(HealthView.as_view()), name="health"),
    path("api/auth/", include("accounts.urls")),
    path("api/team/", include("accounts.team_urls")),
    path("api/jobs/", include("jobs.urls")),
    path("api/careers/", include("jobs.public_urls")),
    path("api/careers/", include("candidates.public_urls")),
    path("api/careers/", include("privacy.public_urls")),
    path("api/answers/", include("answers.public_urls")),
    path("api/portal/", include("candidates.portal_urls")),
    path("api/data-requests/", include("privacy.request_urls")),
    path("api/", include("interviews.urls")),
    path("api/", include("scorecards.urls")),
    path("api/", include("shortlists.urls")),
    path("api/", include("analytics.urls")),
    path("api/", include("privacy.urls")),
    path(
        "api/media/<str:token>/master.m3u8",
        no_transaction(answer_views.stream_master),
        name="answer-stream",
    ),
    path(
        "api/media/<str:token>/<int:height>p/index.m3u8",
        no_transaction(answer_views.stream_rendition),
        name="answer-stream-rendition",
    ),
    path(
        "api/jobs/<uuid:pk>/applications/",
        JobApplicationsView.as_view(),
        name="job-applications",
    ),
    path("api/applications/<int:pk>/", profile.ProfileView.as_view(), name="application"),
    path(
        "api/applications/<int:pk>/answers/",
        answer_views.AnswersView.as_view(),
        name="answers-team",
    ),
    path(
        "api/applications/<int:pk>/answers/invite/",
        answer_views.InviteView.as_view(),
        name="answers-invite",
    ),
    path(
        "api/applications/<int:pk>/answers/<int:question_id>/clips/",
        answer_team_views.ClipCreateView.as_view(),
        name="answer-clips",
    ),
    path("api/clips/<str:token>/", answer_team_views.ClipView.as_view(), name="clip"),
    path(
        "api/jobs/<uuid:pk>/answers/search/",
        answer_team_views.AnswersSearchView.as_view(),
        name="answers-search",
    ),
    path(
        "api/applications/<int:pk>/reveal/", profile.RevealView.as_view(), name="reveal-candidate"
    ),
    path("api/applications/<int:pk>/resume/", profile.ResumeView.as_view(), name="resume-link"),
    path(
        "api/applications/<int:pk>/resume/text/",
        screening_views.ResumeTextView.as_view(),
        name="resume-text",
    ),
    path(
        "api/applications/<int:pk>/resume/reprocess/",
        screening_views.ReprocessView.as_view(),
        name="resume-reprocess",
    ),
    path(
        "api/applications/<int:pk>/screening/",
        screening_views.ScreeningView.as_view(),
        name="screening",
    ),
    path(
        "api/applications/<int:pk>/screening/rerun/",
        screening_views.RescreenView.as_view(),
        name="screening-rerun",
    ),
    path(
        "api/applications/<int:pk>/screening/requirements/<int:requirement_id>/override/",
        screening_views.OverrideView.as_view(),
        name="screening-override",
    ),
    path(
        "api/screening/dictionary/",
        screening_views.DictionaryView.as_view(),
        name="screening-dictionary",
    ),
    path(
        "api/screening/dictionary/<int:pk>/",
        screening_views.DictionaryEntryView.as_view(),
        name="screening-dictionary-entry",
    ),
    path(
        "api/applications/<int:pk>/timeline/",
        profile.TimelineView.as_view(),
        name="application-timeline",
    ),
    path(
        "api/applications/<int:pk>/comments/",
        profile.CommentsView.as_view(),
        name="application-comments",
    ),
    path(
        "api/applications/<int:pk>/interviewers/",
        profile.InterviewersView.as_view(),
        name="application-interviewers",
    ),
    path(
        "api/applications/<int:pk>/emails/",
        messaging_views.ApplicationEmailsView.as_view(),
        name="application-emails",
    ),
    path(
        "api/applications/<int:pk>/emails/draft/",
        messaging_views.DraftView.as_view(),
        name="application-email-draft",
    ),
    path("api/emails/<int:pk>/retry/", messaging_views.RetryView.as_view(), name="email-retry"),
    path("api/emails/<int:pk>/cancel/", messaging_views.CancelView.as_view(), name="email-cancel"),
    path("api/email-templates/", messaging_views.TemplatesView.as_view(), name="email-templates"),
    path(
        "api/email-templates/<str:kind>/<str:language>/",
        messaging_views.TemplateDetailView.as_view(),
        name="email-template",
    ),
    path("api/notifications/", profile.InboxView.as_view(), name="notifications"),
    path("api/notifications/read/", profile.MarkReadView.as_view(), name="notifications-read"),
    path(
        "api/applications/<int:pk>/move/",
        MoveApplicationView.as_view(),
        name="application-move",
    ),
    path("api/company/", CurrentCompanyView.as_view(), name="company"),
    path("api/audit/", AuditLogView.as_view(), name="audit"),
    path("api/invitations/", include(invitation_urls)),
    path("api/schema/", no_transaction(SpectacularAPIView.as_view()), name="schema"),
    path(
        "api/docs/",
        no_transaction(SpectacularSwaggerView.as_view(url_name="schema")),
        name="docs",
    ),
]
