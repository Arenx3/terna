from django.urls import path

from scorecards import views

urlpatterns = [
    path("jobs/<uuid:pk>/competencies/", views.CompetenciesView.as_view(), name="competencies"),
    path("interviews/<uuid:pk>/scorecard/", views.MyScorecardView.as_view(), name="my-scorecard"),
    path(
        "interviews/<uuid:pk>/scorecard/submit/",
        views.SubmitScorecardView.as_view(),
        name="scorecard-submit",
    ),
    path(
        "interviews/<uuid:pk>/scorecard/correct/",
        views.CorrectScorecardView.as_view(),
        name="scorecard-correct",
    ),
    path(
        "applications/<int:pk>/scorecards/",
        views.ApplicationScorecardsView.as_view(),
        name="application-scorecards",
    ),
]
