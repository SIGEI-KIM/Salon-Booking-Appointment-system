import os

from django.core.management.base import BaseCommand, CommandError
from accounts.models import User


class Command(BaseCommand):
    help = "Create the system administrator account if it does not exist."

    def handle(self, *args, **options):
        email = os.getenv("INITIAL_ADMIN_EMAIL", "admin@gmail.com")
        password = os.getenv("INITIAL_ADMIN_PASSWORD")

        if not password:
            raise CommandError(
                "Set INITIAL_ADMIN_PASSWORD in the environment before running this command."
            )

        admin, created = User.objects.get_or_create(
            email=email,
            defaults={
                "username": email,
                "full_name": "System Administrator",
                "role": User.Role.ADMIN,
                "is_staff": True,
                "is_superuser": True,
            },
        )

        if created:
            admin.set_password(password)
            admin.save()
            self.stdout.write(
                self.style.SUCCESS(f"Administrator created: {email}")
            )
        else:
            self.stdout.write(
                f"Administrator already exists: {email}; password unchanged."
            )