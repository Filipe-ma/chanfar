from django.urls import path
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("sms-purchases", views.SmsPurchaseViewSet, basename="sms-purchase")

urlpatterns = [
    path("sms-wallet/", views.SmsWalletView.as_view(), name="sms-wallet"),
] + router.urls
