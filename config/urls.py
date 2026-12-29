from django.conf import settings
from django.contrib import admin
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

urlpatterns = [
    path("admin/", admin.site.urls),

    path("api/accounts/", include("accounts.urls")),
    path("api/inventory/", include("inventory.urls")),
    path("api/sales/", include("sales.urls")),
    path("api/sales/", include("finance.customers")),
    path("api/finance/", include("finance.urls")),
    path("api/maintenance/", include("maintenance.urls")),
    path("api/suppliers/", include("suppliers.urls")),
    path("api/payments/", include("billing.payment_urls")),
    path("api/webhooks/", include("billing.webhook_urls")),

]

if settings.DEBUG:  # documentação da API só em desenvolvimento
    urlpatterns += [
        path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
        path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="swagger-ui"),
    ]
