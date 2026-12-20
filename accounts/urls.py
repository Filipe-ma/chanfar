from django.urls import include, path
from rest_framework.routers import DefaultRouter
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from . import views

router = DefaultRouter()
router.register("employees", views.EmployeeViewSet, basename="employee")
router.register("roles", views.RoleViewSet, basename="role")
router.register("invitations", views.InvitationViewSet, basename="invitation")
router.register("admin/companies", views.SuperadminCompanyViewSet, basename="admin-company")

urlpatterns = [
    path("auth/register/", views.RegisterView.as_view(), name="register"),
    path("auth/login/", TokenObtainPairView.as_view(), name="token_obtain_pair"),
    path("auth/refresh/", TokenRefreshView.as_view(), name="token_refresh"),
    path("auth/me/", views.MeView.as_view(), name="me"),

    path("company/create/", views.CreateCompanyView.as_view(), name="company_create"),
    path("company/join/", views.JoinCompanyView.as_view(), name="company_join"),
    path("company/me/", views.CompanyDetailView.as_view(), name="company_detail"),
    path("company/request-reactivation/", views.RequestReactivationView.as_view(), name="company_reactivation"),

    path("plans/", views.PlanListView.as_view(), name="plans"),

    path("permissions/", views.PermissionCatalogView.as_view(), name="permission_catalog"),
    path("companies/mine/", views.MyCompaniesView.as_view(), name="my_companies"),
    path("companies/switch/", views.SwitchCompanyView.as_view(), name="switch_company"),
    # Convite por token (página pública /invite/<token> do frontend)
    path("invitations/token/<str:token>/", views.InvitationDetailView.as_view(), name="invitation_detail"),
    path("invitations/token/<str:token>/accept/", views.InvitationAcceptView.as_view(), name="invitation_accept"),

    path("", include(router.urls)),
]
