from rest_framework import serializers
from .models import Stylist, StylistSchedule


class StylistScheduleSerializer(serializers.ModelSerializer):
    class Meta:
        model = StylistSchedule
        fields = "__all__"


class StylistSerializer(serializers.ModelSerializer):
    schedules = StylistScheduleSerializer(many=True, read_only=True)

    class Meta:
        model = Stylist
        fields = ["id", "full_name", "phone_number", "email", "is_active", "schedules"]
