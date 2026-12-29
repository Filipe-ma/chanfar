from django.urls import path
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("sales", views.SaleViewSet, basename="sale")
router.register("quotations", views.QuotationViewSet, basename="quotation")
router.register("online-orders", views.OnlineOrderViewSet, basename="online-order")

router.register("offers", views.OfferViewSet, basename="offer")

urlpatterns = [
    path("dashboard/", views.DashboardView.as_view(), name="dashboard"),
] + router.urls
