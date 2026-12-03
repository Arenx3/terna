from django.urls import path

from privacy import views

urlpatterns = [
    path("<slug:slug>/privacy/", views.PublicNoticeView.as_view(), name="careers-privacy"),
]
