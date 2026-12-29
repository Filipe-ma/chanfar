from django.urls import path

from . import payment_views

urlpatterns = [
    path("sale/create/", payment_views.CreateSalePaymentView.as_view(), name="sale-payment-create"),
    path("sale/status/", payment_views.SalePaymentStatusView.as_view(), name="sale-payment-status"),
]
