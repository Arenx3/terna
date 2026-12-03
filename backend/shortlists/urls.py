from django.urls import path

from shortlists import views

urlpatterns = [
    path("jobs/<uuid:pk>/shortlist/", views.ShortlistView.as_view(), name="shortlist"),
    path("jobs/<uuid:pk>/shortlist/share/", views.ShareView.as_view(), name="shortlist-share"),
    path(
        "jobs/<uuid:pk>/shortlist/closing/", views.ClosingView.as_view(), name="shortlist-closing"
    ),
    path("jobs/<uuid:pk>/shortlist/decide/", views.DecideView.as_view(), name="shortlist-decide"),
    path("shortlists/<str:token>/", views.SharedShortlistView.as_view(), name="shortlist-shared"),
]
