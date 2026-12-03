import logging

from django.conf import settings
from django.contrib.auth.tokens import default_token_generator
from django.contrib.auth.hashers import make_password
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
import requests
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework import status
from rest_framework.viewsets import ModelViewSet
from google.auth.exceptions import GoogleAuthError
from google.auth.transport.requests import Request as GoogleRequest
from google.oauth2 import id_token
from rest_framework_simplejwt.tokens import RefreshToken
from accounts.permissions import IsAdmin

from .models import User

from .serializers import (
    PasswordResetConfirmSerializer,
    PasswordResetRequestSerializer,
    RegisterSerializer,
    UserSerializer,
)


logger = logging.getLogger(__name__)


class RegisterView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = RegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        return Response(UserSerializer(user).data, status=status.HTTP_201_CREATED)


class GoogleLoginView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        client_id = getattr(settings, "GOOGLE_OAUTH_CLIENT_ID", "")
        if not client_id:
            return Response(
                {"detail": "Google authentication is not configured. Set GOOGLE_OAUTH_CLIENT_ID on the server."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        credential = request.data.get("credential")
        if not isinstance(credential, str) or not credential:
            return Response({"detail": "A Google credential is required."}, status=status.HTTP_400_BAD_REQUEST)

        try:
            claims = id_token.verify_oauth2_token(credential, GoogleRequest(), client_id)
        except (ValueError, GoogleAuthError):
            return Response({"detail": "The Google credential is invalid or expired."}, status=status.HTTP_401_UNAUTHORIZED)

        email = claims.get("email")
        if claims.get("email_verified") is not True or not isinstance(email, str) or not claims.get("sub"):
            return Response({"detail": "A verified Google email is required."}, status=status.HTTP_401_UNAUTHORIZED)

        email = email.strip().lower()
        if not email:
            return Response({"detail": "A verified Google email is required."}, status=status.HTTP_401_UNAUTHORIZED)

        full_name = (claims.get("name") or "").strip() or email.split("@", 1)[0]
        user, created = User.objects.get_or_create(
            email=email,
            defaults={
                "username": email,
                "full_name": full_name,
                "phone_number": "",
                "role": User.Role.CUSTOMER,
                "password": make_password(None),
            },
        )
        if not user.is_active:
            return Response({"detail": "This account is inactive."}, status=status.HTTP_403_FORBIDDEN)
        if user.role != User.Role.CUSTOMER:
            return Response({"detail": "Google authentication is only available for customer accounts."}, status=status.HTTP_403_FORBIDDEN)

        refresh = RefreshToken.for_user(user)
        return Response(
            {
                "access": str(refresh.access_token),
                "refresh": str(refresh),
                "user": UserSerializer(user).data,
            },
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class ProfileView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(UserSerializer(request.user).data)

    def patch(self, request):
        serializer = UserSerializer(request.user, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)


class PasswordResetView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = PasswordResetRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        if not settings.RESEND_API_KEY or not settings.DEFAULT_FROM_EMAIL:
            return Response(
                {
                    "detail": (
                        "Password reset email is not configured. Set RESEND_API_KEY and "
                        "DEFAULT_FROM_EMAIL in backend/.env."
                    )
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        user = User.objects.filter(
            email__iexact=serializer.validated_data["email"],
            is_active=True,
        ).first()
        if user and user.has_usable_password():
            uid = urlsafe_base64_encode(force_bytes(user.pk))
            token = default_token_generator.make_token(user)
            reset_url = (
                f"{settings.FRONTEND_URL}/reset-password/{uid}/{token}"
            )
            message = (
                f"Hello {user.full_name or user.email},\n\n"
                "We received a request to reset your Luxe Hair Studio account password. "
                "Use the link below to choose a new password:\n\n"
                f"{reset_url}\n\n"
                "If you did not request this, you can ignore this email. "
                "The link will expire for your security."
            )
            try:
                resend_response = requests.post(
                    "https://api.resend.com/emails",
                    headers={
                        "Authorization": f"Bearer {settings.RESEND_API_KEY}",
                        "Content-Type": "application/json",
                    },
                    json={
                        "from": settings.DEFAULT_FROM_EMAIL,
                        "to": [user.email],
                        "subject": "Reset your Luxe Hair Studio password",
                        "text": message,
                    },
                    timeout=(5, 15),
                )
                resend_response.raise_for_status()
            except requests.RequestException:
                logger.exception("Resend password reset email request failed.")
                return Response(
                    {"detail": "Unable to send password reset email. Please try again later."},
                    status=status.HTTP_503_SERVICE_UNAVAILABLE,
                )

        return Response(
            {
                "detail": "We’ve sent you a link to your email to reset your password."
            },
            status=status.HTTP_200_OK,
        )


class PasswordResetConfirmView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = PasswordResetConfirmSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(
            {"detail": "Your password has been reset. You can now sign in."},
            status=status.HTTP_200_OK,
        )


class LogoutView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        return Response({"detail": "Successfully logged out."}, status=status.HTTP_200_OK)


class CustomerViewSet(ModelViewSet):
    serializer_class = UserSerializer
    permission_classes = [IsAdmin]

    def get_queryset(self):
        if getattr(self.request.user, "role", None) == User.Role.ADMIN:
            return User.objects.filter(role=User.Role.CUSTOMER).order_by("-date_joined")
        return User.objects.none()

# Create your views here.
