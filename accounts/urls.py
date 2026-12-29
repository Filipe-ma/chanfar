from django.urls import include, path
from rest_framework.routers import DefaultRouter
from rest_framework_simplejwt.views import TokenRefreshView

from . import views

router = DefaultRouter()
router.register("employees", views.EmployeeViewSet, basename="employee")
router.register("roles", views.RoleViewSet, basename="role")

urlpatterns = [
    path("auth/login/", views.LoginView.as_view(), name="token_obtain_pair"),
    path("auth/refresh/", TokenRefreshView.as_view(), name="token_refresh"),
    path("auth/logout/", views.LogoutView.as_view(), name="logout"),
    path("auth/me/", views.MeView.as_view(), name="me"),
    path("company/me/", views.CompanyDetailView.as_view(), name="company_detail"),
    path("permissions/", views.PermissionCatalogView.as_view(), name="permission_catalog"),
    path("companies/mine/", views.MyCompaniesView.as_view(), name="my_companies"),
    path("companies/switch/", views.SwitchCompanyView.as_view(), name="switch_company"),
    path("", include(router.urls)),
]
