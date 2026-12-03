from rest_framework import serializers
from .models import Hairstyle, HairstyleCategory


class HairstyleCategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = HairstyleCategory
        fields = "__all__"


class HairstyleSerializer(serializers.ModelSerializer):
    category_name = serializers.CharField(source="category.category_name", read_only=True)
    is_available = serializers.BooleanField(required=False, default=True)

    class Meta:
        model = Hairstyle
        fields = [
            "id", "category", "category_name", "hairstyle_name", "description",
            "image", "price", "duration_minutes", "is_available", "created_at", "updated_at",
        ]
