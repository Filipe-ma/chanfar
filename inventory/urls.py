from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("products", views.ProductViewSet, basename="product")
router.register("departments", views.DepartmentViewSet, basename="department")
router.register("tax-categories", views.TaxCategoryViewSet, basename="tax-category")

urlpatterns = router.urls
