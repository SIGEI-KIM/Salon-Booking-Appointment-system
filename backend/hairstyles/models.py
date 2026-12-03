from django.db import models


class HairstyleCategory(models.Model):
    category_name = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True)

    class Meta:
        verbose_name_plural = "Hairstyle categories"
        ordering = ["category_name"]

    def __str__(self):
        return self.category_name


class Hairstyle(models.Model):
    category = models.ForeignKey(
        HairstyleCategory, related_name="hairstyles", on_delete=models.PROTECT
    )
    hairstyle_name = models.CharField(max_length=150)
    description = models.TextField()
    image = models.ImageField(upload_to="hairstyles/", blank=True, null=True)
    price = models.DecimalField(max_digits=10, decimal_places=2)
    duration_minutes = models.PositiveIntegerField()
    is_available = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["hairstyle_name"]

    def __str__(self):
        return self.hairstyle_name

# Create your models here.
