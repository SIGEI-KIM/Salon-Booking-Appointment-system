from datetime import date, time, timedelta

from rest_framework.test import APITestCase

from accounts.models import User
from appointments.models import Appointment
from stylists.models import Stylist
from .models import Hairstyle, HairstyleCategory


class HairstyleAvailabilityTests(APITestCase):
    def test_admin_created_multipart_hairstyle_is_visible_publicly(self):
        admin = User.objects.create_user(
            username="admin@example.com",
            email="admin@example.com",
            password="AdminPass123!",
            full_name="Admin",
            role=User.Role.ADMIN,
        )
        category = HairstyleCategory.objects.create(category_name="Braids")
        self.client.force_authenticate(admin)

        response = self.client.post(
            "/api/hairstyles/",
            {
                "category": category.id,
                "hairstyle_name": "Spring Twists",
                "description": "Natural-looking twists.",
                "price": "2500.00",
                "duration_minutes": 120,
            },
            format="multipart",
        )

        self.assertEqual(response.status_code, 201)
        hairstyle = Hairstyle.objects.get(hairstyle_name="Spring Twists")
        self.assertTrue(hairstyle.is_available)

        self.client.force_authenticate(user=None)
        public_response = self.client.get("/api/hairstyles/")
        self.assertEqual(public_response.status_code, 200)
        self.assertEqual(
            [item["id"] for item in public_response.data["results"]],
            [hairstyle.id],
        )


class HairstyleManagementTests(APITestCase):
    def setUp(self):
        admin = User.objects.create_user(
            username="admin@example.com",
            email="admin@example.com",
            password="AdminPass123!",
            full_name="Admin",
            role=User.Role.ADMIN,
        )
        self.customer = User.objects.create_user(
            username="customer@example.com",
            email="customer@example.com",
            password="CustomerPass123!",
            full_name="Customer",
        )
        self.category = HairstyleCategory.objects.create(category_name="Braids")
        self.hairstyle = Hairstyle.objects.create(
            category=self.category,
            hairstyle_name="Spring Twists",
            description="Natural-looking twists.",
            price="2500.00",
            duration_minutes=120,
        )
        self.stylist = Stylist.objects.create(full_name="Alex Stylist")
        self.client.force_authenticate(admin)

    def test_admin_can_delete_hairstyle_without_appointment_history(self):
        response = self.client.delete(f"/api/hairstyles/{self.hairstyle.id}/")

        self.assertEqual(response.status_code, 204)
        self.assertFalse(Hairstyle.objects.filter(pk=self.hairstyle.id).exists())

    def test_admin_gets_clear_error_when_hairstyle_has_appointment_history(self):
        Appointment.objects.create(
            customer=self.customer,
            hairstyle=self.hairstyle,
            stylist=self.stylist,
            appointment_date=date.today() + timedelta(days=10),
            start_time=time(10, 0),
            end_time=time(12, 0),
            total_price=self.hairstyle.price,
            deposit_amount=1250,
        )

        response = self.client.delete(f"/api/hairstyles/{self.hairstyle.id}/")

        self.assertEqual(response.status_code, 400)
        self.assertIn("appointment history", response.data["detail"])
        self.assertTrue(Hairstyle.objects.filter(pk=self.hairstyle.id).exists())

    def test_admin_can_hide_hairstyle_from_public_catalog(self):
        response = self.client.patch(
            f"/api/hairstyles/{self.hairstyle.id}/",
            {"is_available": False},
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.data["is_available"])

        self.client.force_authenticate(user=None)
        public_response = self.client.get("/api/hairstyles/")

        self.assertEqual(public_response.status_code, 200)
        self.assertEqual(public_response.data["results"], [])
