from datetime import date, time, timedelta

from rest_framework.test import APITestCase

from accounts.models import User
from appointments.models import Appointment
from hairstyles.models import Hairstyle, HairstyleCategory
from .models import Stylist


class StylistManagementTests(APITestCase):
    def setUp(self):
        admin = User.objects.create_user(
            username="admin@example.com",
            email="admin@example.com",
            password="AdminPass123!",
            full_name="Admin",
            role=User.Role.ADMIN,
        )
        self.client.force_authenticate(admin)
        self.stylist = Stylist.objects.create(
            full_name="Alex Stylist",
            email="alex@example.com",
        )

    def test_admin_can_update_and_delete_stylist_without_bookings(self):
        update_response = self.client.patch(
            f"/api/stylists/{self.stylist.id}/",
            {"full_name": "Alex Updated", "is_active": False},
            format="json",
        )
        self.assertEqual(update_response.status_code, 200)
        self.stylist.refresh_from_db()
        self.assertEqual(self.stylist.full_name, "Alex Updated")
        self.assertFalse(self.stylist.is_active)

        delete_response = self.client.delete(f"/api/stylists/{self.stylist.id}/")
        self.assertEqual(delete_response.status_code, 204)
        self.assertFalse(Stylist.objects.filter(pk=self.stylist.id).exists())

    def test_admin_cannot_delete_stylist_with_appointment_history(self):
        customer = User.objects.create_user(
            username="customer@example.com",
            email="customer@example.com",
            password="CustomerPass123!",
            full_name="Customer",
        )
        category = HairstyleCategory.objects.create(category_name="Braids")
        hairstyle = Hairstyle.objects.create(
            category=category,
            hairstyle_name="Braids",
            description="Braids",
            price="2500.00",
            duration_minutes=60,
        )
        Appointment.objects.create(
            customer=customer,
            hairstyle=hairstyle,
            stylist=self.stylist,
            appointment_date=date.today() + timedelta(days=10),
            start_time=time(10, 0),
            end_time=time(11, 0),
            total_price=hairstyle.price,
            deposit_amount=1250,
        )

        response = self.client.delete(f"/api/stylists/{self.stylist.id}/")
        self.assertEqual(response.status_code, 400)
        self.assertIn("cannot be deleted", response.data["detail"])
        self.assertTrue(Stylist.objects.filter(pk=self.stylist.id).exists())
