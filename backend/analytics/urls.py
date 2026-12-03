from django.urls import path

from analytics import views

urlpatterns = [
    path("analytics/", views.AnalyticsView.as_view(), name="analytics"),
    path("analytics/alerts/", views.AlertSettingsView.as_view(), name="analytics-alerts"),
]
