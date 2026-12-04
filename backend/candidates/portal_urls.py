from django.urls import path

from candidates import portal_views
from interviews import portal_views as interviews
from privacy import request_views as data_requests

urlpatterns = [
    path(
        "<str:token>/interviews/<uuid:pk>/slots/",
        interviews.PortalSlotsView.as_view(),
        name="portal-interview-slots",
    ),
    path(
        "<str:token>/interviews/<uuid:pk>/book/",
        interviews.PortalBookView.as_view(),
        name="portal-interview-book",
    ),
    path(
        "<str:token>/interviews/<uuid:pk>/calendar/",
        interviews.PortalCalendarView.as_view(),
        name="portal-interview-calendar",
    ),
    path("<str:token>/", portal_views.PortalPageView.as_view(), name="portal"),
    path("<str:token>/renew/", portal_views.RenewView.as_view(), name="portal-renew"),
    path(
        "<str:token>/requests/",
        data_requests.PortalRequestsView.as_view(),
        name="portal-data-requests",
    ),
    path(
        "<str:token>/applications/<int:pk>/withdraw/",
        portal_views.WithdrawView.as_view(),
        name="portal-withdraw",
    ),
]
