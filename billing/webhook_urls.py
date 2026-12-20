from django.urls import path

from . import payment_views

# Montado em /api/webhooks/
urlpatterns = [
    path("debitopay/", payment_views.DebitoPayWebhookView.as_view(), name="debitopay-webhook"),
]
