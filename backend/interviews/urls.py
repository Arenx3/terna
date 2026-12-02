from django.urls import path

from interviews import views

urlpatterns = [
    path("me/schedule/", views.MyScheduleView.as_view(), name="my-schedule"),
    path("me/time-off/", views.MyTimeOffView.as_view(), name="my-time-off"),
    path("me/time-off/<int:pk>/", views.MyTimeOffItemView.as_view(), name="my-time-off-item"),
    path(
        "applications/<int:pk>/interviews/",
        views.ApplicationInterviewsView.as_view(),
        name="application-interviews",
    ),
    path(
        "interviews/<uuid:pk>/cancel/",
        views.InterviewCancelView.as_view(),
        name="interview-cancel",
    ),
    path("interviews/<uuid:pk>/slots/", views.InterviewSlotsView.as_view(), name="interview-slots"),
]
