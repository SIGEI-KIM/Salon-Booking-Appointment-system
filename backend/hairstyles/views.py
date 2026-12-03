from django.db.models.deletion import ProtectedError
from rest_framework import status, viewsets
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from accounts.permissions import IsAdmin
from appointments.models import Appointment

from .models import Hairstyle, HairstyleCategory
from .serializers import HairstyleCategorySerializer, HairstyleSerializer


class CategoryViewSet(viewsets.ModelViewSet):
    queryset = HairstyleCategory.objects.all()
    serializer_class = HairstyleCategorySerializer

    def get_permissions(self):
        if self.action in ["list", "retrieve"]:
            return [AllowAny()]
        return [IsAdmin()]


class HairstyleViewSet(viewsets.ModelViewSet):
    queryset = Hairstyle.objects.filter(is_available=True)
    serializer_class = HairstyleSerializer
    search_fields = ["hairstyle_name", "description"]
    ordering_fields = ["price", "hairstyle_name", "created_at"]

    def get_queryset(self):
        queryset = super().get_queryset()
        category = self.request.query_params.get("category")
        if category:
            queryset = queryset.filter(category_id=category)
        if getattr(self.request.user, "role", None) == "admin":
            queryset = Hairstyle.objects.all()
        return queryset

    def get_permissions(self):
        if self.action in ["list", "retrieve"]:
            return [AllowAny()]
        return [IsAdmin()]

    def destroy(self, request, *args, **kwargs):
        hairstyle = self.get_object()
        if Appointment.objects.filter(hairstyle=hairstyle).exists():
            return Response(
                {
                    "detail": (
                        "This hairstyle has appointment history and cannot be deleted. "
                        "Hide it from new bookings instead."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            return super().destroy(request, *args, **kwargs)
        except ProtectedError:
            return Response(
                {
                    "detail": (
                        "This hairstyle has appointment history and cannot be deleted. "
                        "Hide it from new bookings instead."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

# Create your views here.
