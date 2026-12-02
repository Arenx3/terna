from django.urls import path

from scorecards import calibration_views, views

urlpatterns = [
    path("calibration/", calibration_views.CalibrationView.as_view(), name="calibration"),
    path(
        "calibration/<uuid:user_id>/",
        calibration_views.CalibrationEvidenceView.as_view(),
        name="calibration-evidence",
    ),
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
