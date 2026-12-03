from rest_framework import viewsets
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework import status
from accounts.permissions import IsAdmin

from appointments.models import Appointment
from .models import Stylist, StylistSchedule
from .serializers import StylistSerializer, StylistScheduleSerializer


class StylistViewSet(viewsets.ModelViewSet):
    queryset = Stylist.objects.all()
    serializer_class = StylistSerializer

    def get_queryset(self):
        queryset = super().get_queryset()
        if getattr(self.request.user, "role", None) != "admin":
            queryset = queryset.filter(is_active=True)
        return queryset

    def get_permissions(self):
        if self.action in ["list", "retrieve"]:
            return [AllowAny()]
        return [IsAdmin()]

    def destroy(self, request, *args, **kwargs):
        stylist = self.get_object()
        if Appointment.objects.filter(stylist=stylist).exists():
            return Response(
                {"detail": "This stylist has appointment history and cannot be deleted. Deactivate the stylist instead."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return super().destroy(request, *args, **kwargs)


class StylistScheduleViewSet(viewsets.ModelViewSet):
    queryset = StylistSchedule.objects.all()
    serializer_class = StylistScheduleSerializer
    permission_classes = [IsAdmin]

# Create your views here.
