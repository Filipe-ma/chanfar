from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("records", views.MaintenanceViewSet, basename="maintenance")

urlpatterns = router.urls
