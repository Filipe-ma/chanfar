from django.urls import path
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("cash", views.CashViewSet, basename="cash")
router.register("payables", views.PayableViewSet, basename="payable")
router.register("returns", views.ReturnViewSet, basename="return")
router.register("counts", views.CountViewSet, basename="count")

urlpatterns = [path("report/", views.ReportView.as_view(), name="report"), *router.urls]
