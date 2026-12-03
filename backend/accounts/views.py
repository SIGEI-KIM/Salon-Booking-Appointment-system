from django.conf import settings
from django.contrib.auth.hashers import make_password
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
from .serializers import RegisterSerializer, UserSerializer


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
        email = request.data.get("email", "").lower()
        if not email:
            return Response({"detail": "Email is required."}, status=400)
        return Response({"detail": "If an account exists, reset instructions will be sent."})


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
