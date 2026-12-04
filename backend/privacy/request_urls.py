from django.urls import path

from privacy import request_views

urlpatterns = [
    path(
        "confirm/<str:token>/",
        request_views.ConfirmView.as_view(),
        name="data-request-confirm",
    ),
    path(
        "export/<str:token>/",
        request_views.ExportDownloadView.as_view(),
        name="data-request-export",
    ),
]
