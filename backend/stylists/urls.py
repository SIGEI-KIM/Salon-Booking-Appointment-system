from rest_framework.routers import DefaultRouter
from .views import StylistScheduleViewSet, StylistViewSet

router = DefaultRouter()
router.register("stylists", StylistViewSet)
router.register("schedules", StylistScheduleViewSet)
urlpatterns = router.urls
