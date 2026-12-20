from django.urls import path
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("sales", views.SaleViewSet, basename="sale")

urlpatterns = [
    path("dashboard/", views.DashboardView.as_view(), name="dashboard"),
] + router.urls
