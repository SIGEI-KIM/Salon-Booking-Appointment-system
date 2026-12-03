from django.urls import path
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from rest_framework.routers import DefaultRouter

from .views import CustomerViewSet, GoogleLoginView, LogoutView, PasswordResetView, ProfileView, RegisterView

router = DefaultRouter()
router.register("customers", CustomerViewSet, basename="customer")

urlpatterns = [
    path("register/", RegisterView.as_view()),
    path("google/", GoogleLoginView.as_view()),
    path("login/", TokenObtainPairView.as_view()),
    path("token/refresh/", TokenRefreshView.as_view()),
    path("password-reset/", PasswordResetView.as_view()),
    path("logout/", LogoutView.as_view()),
    path("profile/", ProfileView.as_view()),
]

urlpatterns += router.urls
