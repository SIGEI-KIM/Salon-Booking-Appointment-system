from django.conf import settings
from django.db import models


class Stylist(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="stylist_profile",
    )
    full_name = models.CharField(max_length=255)
    phone_number = models.CharField(max_length=30, blank=True)
    email = models.EmailField(blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["full_name"]

    def __str__(self):
        return self.full_name


class StylistSchedule(models.Model):
    stylist = models.ForeignKey(
        Stylist, related_name="schedules", on_delete=models.CASCADE
    )
    working_day = models.PositiveSmallIntegerField(
        choices=[(day, day_name) for day, day_name in enumerate(
            ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
        )]
    )
    start_time = models.TimeField()
    end_time = models.TimeField()
    is_available = models.BooleanField(default=True)

    class Meta:
        ordering = ["working_day", "start_time"]
        unique_together = ("stylist", "working_day", "start_time")

# Create your models here.
