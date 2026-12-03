from django.core.management.base import BaseCommand

from accounts.models import User
from hairstyles.models import Hairstyle, HairstyleCategory
from stylists.models import Stylist


class Command(BaseCommand):
    help = "Create the system administrator account."

    def handle(self, *args, **options):
        admin, created = User.objects.get_or_create(
            email="admin@gmail.com",
            defaults={
                "username": "admin@gmail.com",
                "full_name": "System Administrator",
                "role": User.Role.ADMIN,
                "is_staff": True,
                "is_superuser": True,
            },
        )
        admin.full_name = "System Administrator"
        admin.role = User.Role.ADMIN
        admin.is_staff = True
        admin.is_superuser = True
        admin.set_password("admin123456")
        admin.save()

        # Disable data inserted by the old demo seed command while preserving
        # appointment history that may reference it.
        Hairstyle.objects.filter(
            hairstyle_name__in=["Knotless Braids", "Silk Press", "Soft Glam Sew-In"]
        ).update(is_available=False)
        Stylist.objects.filter(email="stylist@luxesalon.com").update(is_active=False)

        action = "created" if created else "updated"
        self.stdout.write(
            self.style.SUCCESS(f"Administrator account {action}: admin@gmail.com")
        )
