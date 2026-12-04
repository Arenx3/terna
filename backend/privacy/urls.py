from django.urls import path

from privacy import request_views, views

urlpatterns = [
    path("privacy/", views.PrivacySettingsView.as_view(), name="privacy"),
    path("privacy/notice/", views.NoticeView.as_view(), name="privacy-notice"),
    path("applications/<int:pk>/hold/", views.HoldView.as_view(), name="application-hold"),
    path("privacy/requests/", request_views.InboxView.as_view(), name="data-requests"),
    path(
        "privacy/requests/<int:pk>/",
        request_views.InboxDetailView.as_view(),
        name="data-request",
    ),
    path(
        "privacy/requests/<int:pk>/start/",
        request_views.StartView.as_view(),
        name="data-request-start",
    ),
    path(
        "privacy/requests/<int:pk>/resolve/",
        request_views.ResolveView.as_view(),
        name="data-request-resolve",
    ),
    path(
        "privacy/requests/<int:pk>/reject/",
        request_views.RejectView.as_view(),
        name="data-request-reject",
    ),
]
