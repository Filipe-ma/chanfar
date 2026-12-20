from django.urls import path

from . import payment_views

# Montado em /api/payments/
urlpatterns = [
    path("plan/create/", payment_views.CreatePlanPaymentView.as_view(), name="plan-payment-create"),
    path("status/", payment_views.PaymentStatusView.as_view(), name="payment-status"),
    path("sale/create/", payment_views.CreateSalePaymentView.as_view(), name="sale-payment-create"),
    path("sale/status/", payment_views.SalePaymentStatusView.as_view(), name="sale-payment-status"),
    path("earnings/", payment_views.CompanyEarningsView.as_view(), name="company-earnings"),
    path("platform-finance/", payment_views.PlatformFinanceView.as_view(), name="platform-finance"),
    path("payouts/", payment_views.PayoutView.as_view(), name="payouts"),
    path("wallet-balance/", payment_views.WalletBalanceView.as_view(), name="wallet-balance"),
]
