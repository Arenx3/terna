from django.urls import path

from candidates import portal_views, public

urlpatterns = [
    path(
        "<slug:slug>/portal-link/",
        portal_views.LinkRequestView.as_view(),
        name="careers-portal-link",
    ),
    path("<slug:slug>/jobs/<uuid:pk>/apply/", public.ApplyView.as_view(), name="careers-apply"),
    path("<slug:slug>/jobs/<uuid:pk>/uploads/", public.UploadView.as_view(), name="careers-upload"),
]
