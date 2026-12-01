from django.urls import path

from candidates import portal_views

urlpatterns = [
    path("<str:token>/", portal_views.PortalPageView.as_view(), name="portal"),
    path("<str:token>/renew/", portal_views.RenewView.as_view(), name="portal-renew"),
    path(
        "<str:token>/applications/<int:pk>/withdraw/",
        portal_views.WithdrawView.as_view(),
        name="portal-withdraw",
    ),
]
