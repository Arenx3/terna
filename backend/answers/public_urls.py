from django.urls import path

from answers import views

urlpatterns = [
    path("<str:token>/", views.PublicAnswersView.as_view(), name="answers"),
    path("<str:token>/start/", views.PublicStartView.as_view(), name="answers-start"),
    path(
        "<str:token>/questions/<int:question_id>/",
        views.PublicAnswerView.as_view(),
        name="answers-question",
    ),
    path(
        "<str:token>/questions/<int:question_id>/takes/",
        views.PublicTakeView.as_view(),
        name="answers-take",
    ),
    path(
        "<str:token>/questions/<int:question_id>/upload/",
        views.PublicUploadView.as_view(),
        name="answers-upload",
    ),
    path(
        "<str:token>/questions/<int:question_id>/upload/parts/",
        views.PublicUploadPartsView.as_view(),
        name="answers-upload-parts",
    ),
    path("<str:token>/submit/", views.PublicSubmitView.as_view(), name="answers-submit"),
]
