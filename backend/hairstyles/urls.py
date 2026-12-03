from rest_framework.routers import DefaultRouter

from .views import CategoryViewSet, HairstyleViewSet

router = DefaultRouter()
router.register("hairstyles", HairstyleViewSet)
router.register("categories", CategoryViewSet)

urlpatterns = router.urls
