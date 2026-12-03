from django.urls import path

from privacy import views

urlpatterns = [
    path("privacy/", views.PrivacySettingsView.as_view(), name="privacy"),
    path("privacy/notice/", views.NoticeView.as_view(), name="privacy-notice"),
    path("applications/<int:pk>/hold/", views.HoldView.as_view(), name="application-hold"),
]
