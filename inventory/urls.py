from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("products", views.ProductViewSet, basename="product")
router.register("warehouses", views.WarehouseViewSet, basename="warehouse")
router.register("units", views.StockUnitViewSet, basename="stock-unit")
router.register("categories", views.CategoryViewSet, basename="category")
router.register("tax-categories", views.TaxCategoryViewSet, basename="tax-category")

urlpatterns = router.urls
