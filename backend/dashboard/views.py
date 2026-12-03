from django.db.models import Count, Sum
from django.utils import timezone
from accounts.permissions import IsAdmin
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import User
from appointments.models import Appointment
from hairstyles.models import Hairstyle
from appointments.models import SalonSettings
from rest_framework import serializers


class SalonSettingsSerializer(serializers.ModelSerializer):
    class Meta:
        model = SalonSettings
        fields = "__all__"


class DashboardView(APIView):
    permission_classes = [IsAdmin]

    def get(self, request):
        today = timezone.localdate()
        appointments = Appointment.objects.all()
        status_counts = dict(
            appointments.values("booking_status").annotate(total=Count("id")).values_list("booking_status", "total")
        )
        revenue = appointments.filter(booking_status=Appointment.Status.COMPLETED).aggregate(
            total=Sum("total_price")
        )["total"] or 0
        return Response({
            "total_customers": User.objects.filter(role=User.Role.CUSTOMER).count(),
            "total_hairstyles": Hairstyle.objects.count(),
            "total_appointments": appointments.count(),
            "daily_bookings": appointments.filter(appointment_date=today).count(),
            "monthly_bookings": appointments.filter(
                appointment_date__year=today.year, appointment_date__month=today.month
            ).count(),
            "pending": status_counts.get("pending", 0),
            "confirmed": status_counts.get("confirmed", 0),
            "completed": status_counts.get("completed", 0),
            "cancelled": status_counts.get("cancelled", 0),
            "revenue": revenue,
        })


class SalonSettingsView(APIView):
    permission_classes = [IsAdmin]

    def get(self, request):
        settings = SalonSettings.objects.first()
        if not settings:
            settings = SalonSettings.objects.create(
                opening_time="09:00",
                closing_time="18:00",
                working_days=[1, 2, 3, 4, 5, 6],
            )
        return Response(SalonSettingsSerializer(settings).data)

    def put(self, request):
        settings = SalonSettings.objects.first()
        if not settings:
            settings = SalonSettings.objects.create(
                opening_time="09:00",
                closing_time="18:00",
                working_days=[1, 2, 3, 4, 5, 6],
            )
        serializer = SalonSettingsSerializer(settings, data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)

# Create your views here.
