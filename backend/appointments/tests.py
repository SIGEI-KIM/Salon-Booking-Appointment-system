from io import BytesIO
from datetime import date, timedelta
from decimal import Decimal
import json
import requests
import smtplib
import tempfile
from unittest.mock import Mock, patch

from PIL import Image
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APITestCase

from accounts.models import User
from appointments.models import Appointment, DepositProof, MpesaPayment, RefundRequest
from appointments.mpesa import initiate_mpesa_payment, normalize_mpesa_phone
from appointments.scheduling import slot_blocking_appointments
from hairstyles.models import Hairstyle, HairstyleCategory
from stylists.models import Stylist


@override_settings(
    MPESA_CONSUMER_KEY="",
    MPESA_CONSUMER_SECRET="",
    MPESA_SHORTCODE="",
    MPESA_PASSKEY="",
    MPESA_CALLBACK_URL="",
    MPESA_CALLBACK_TOKEN="",
)
class StylistAvailabilityTests(APITestCase):
    def setUp(self):
        self.customer_one = User.objects.create_user(
            username="customer-one@example.com",
            email="customer-one@example.com",
            password="CustomerPass123!",
            full_name="Customer One",
        )
        self.customer_two = User.objects.create_user(
            username="customer-two@example.com",
            email="customer-two@example.com",
            password="CustomerPass123!",
            full_name="Customer Two",
        )
        category = HairstyleCategory.objects.create(category_name="Braids")
        self.hairstyle = Hairstyle.objects.create(
            category=category,
            hairstyle_name="Knotless Braids",
            description="Protective braids.",
            price="3500.00",
            duration_minutes=60,
            is_available=True,
        )
        self.stylist = Stylist.objects.create(
            full_name="Amina Stylist",
            email="amina@example.com",
            is_active=True,
        )
        self.appointment_date = date.today() + timedelta(days=7)

    def book(self, customer, start_time, deposit_amount=1750):
        self.client.force_authenticate(customer)
        return self.client.post(
            "/api/appointments/",
            {
                "hairstyle": self.hairstyle.id,
                "stylist": self.stylist.id,
                "appointment_date": self.appointment_date.isoformat(),
                "start_time": start_time,
                "requested_deposit_amount": deposit_amount,
                "payment_phone_number": "0710307558",
            },
            format="json",
        )

    def test_booked_stylist_time_is_hidden_and_overlapping_booking_is_rejected(self):
        first_booking = self.book(self.customer_one, "09:00")
        self.assertEqual(first_booking.status_code, 201)

        self.client.force_authenticate(self.customer_two)
        availability = self.client.get(
            "/api/availability/",
            {
                "date": self.appointment_date.isoformat(),
                "stylist_id": self.stylist.id,
                "hairstyle_id": self.hairstyle.id,
            },
        )
        self.assertEqual(availability.status_code, 200)
        self.assertNotIn("09:00", availability.data["slots"])
        self.assertNotIn("09:30", availability.data["slots"])
        self.assertIn("10:00", availability.data["slots"])

        overlapping_booking = self.book(self.customer_two, "09:30")
        self.assertEqual(overlapping_booking.status_code, 400)
        self.assertIn("overlaps another appointment", str(overlapping_booking.data))

    def test_adjacent_booking_after_service_duration_is_allowed(self):
        self.assertEqual(self.book(self.customer_one, "09:00").status_code, 201)
        adjacent_booking = self.book(self.customer_two, "10:00")
        self.assertEqual(adjacent_booking.status_code, 201)

    def test_customer_can_choose_minimum_deposit_of_one_shilling(self):
        response = self.book(self.customer_one, "09:00", deposit_amount=1)

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["deposit_amount"], 1)
        self.assertEqual(response.data["total_price"], "3500.00")

    def test_customer_can_choose_full_service_price_as_deposit(self):
        response = self.book(self.customer_one, "09:00", deposit_amount=3500)

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["deposit_amount"], 3500)

    def test_customer_cannot_deposit_more_than_service_price(self):
        response = self.book(self.customer_one, "09:00", deposit_amount=3501)

        self.assertEqual(response.status_code, 400)
        self.assertIn("requested_deposit_amount", response.data)

    def test_unavailable_hairstyle_cannot_be_booked(self):
        self.hairstyle.is_available = False
        self.hairstyle.save(update_fields=["is_available"])

        response = self.book(self.customer_one, "09:00")

        self.assertEqual(response.status_code, 400)
        self.assertIn("hairstyle", response.data)

    def test_expired_unpaid_booking_releases_its_time_slot(self):
        booking = self.book(self.customer_one, "09:00")
        self.assertEqual(booking.status_code, 201)
        Appointment.objects.filter(pk=booking.data["id"]).update(
            created_at=timezone.now() - timedelta(minutes=16)
        )

        self.client.force_authenticate(self.customer_two)
        availability = self.client.get(
            "/api/availability/",
            {
                "date": self.appointment_date.isoformat(),
                "stylist_id": self.stylist.id,
                "hairstyle_id": self.hairstyle.id,
            },
        )

        self.assertEqual(availability.status_code, 200)
        self.assertIn("09:00", availability.data["slots"])

    def test_customer_can_check_availability_while_excluding_own_pending_booking(self):
        booking = self.book(self.customer_one, "09:00")
        self.client.force_authenticate(self.customer_one)

        availability = self.client.get(
            "/api/availability/",
            {
                "date": self.appointment_date.isoformat(),
                "stylist_id": self.stylist.id,
                "hairstyle_id": self.hairstyle.id,
                "appointment_id": booking.data["id"],
            },
        )

        self.assertEqual(availability.status_code, 200)
        self.assertIn("09:00", availability.data["slots"])
        Appointment.objects.filter(pk=booking.data["id"]).update(
            booking_status=Appointment.Status.CONFIRMED
        )
        confirmed_availability = self.client.get(
            "/api/availability/",
            {
                "date": self.appointment_date.isoformat(),
                "stylist_id": self.stylist.id,
                "hairstyle_id": self.hairstyle.id,
                "appointment_id": booking.data["id"],
            },
        )
        self.assertEqual(confirmed_availability.status_code, 200)
        self.assertIn("09:00", confirmed_availability.data["slots"])

    def test_customer_cannot_exclude_another_customers_booking_from_availability(self):
        booking = self.book(self.customer_one, "09:00")
        self.client.force_authenticate(self.customer_two)

        availability = self.client.get(
            "/api/availability/",
            {
                "date": self.appointment_date.isoformat(),
                "stylist_id": self.stylist.id,
                "hairstyle_id": self.hairstyle.id,
                "appointment_id": booking.data["id"],
            },
        )

        self.assertEqual(availability.status_code, 400)
        self.assertEqual(availability.data["detail"], "Invalid appointment selection.")

    def test_customer_can_edit_pending_booking_and_deposit_is_capped_for_cheaper_style(self):
        booking = self.book(self.customer_one, "09:00")
        cheaper_hairstyle = Hairstyle.objects.create(
            category=self.hairstyle.category,
            hairstyle_name="Simple Twists",
            description="A simple protective style.",
            price="1000.00",
            duration_minutes=60,
            is_available=True,
        )
        new_date = self.appointment_date + timedelta(days=1)
        self.client.force_authenticate(self.customer_one)

        response = self.client.patch(
            f"/api/appointments/{booking.data['id']}/",
            {
                "hairstyle": cheaper_hairstyle.id,
                "appointment_date": new_date.isoformat(),
                "start_time": "10:00",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 200, str(response.data))
        self.assertEqual(response.data["hairstyle"], cheaper_hairstyle.id)
        self.assertEqual(response.data["appointment_date"], new_date.isoformat())
        self.assertEqual(response.data["start_time"], "10:00:00")
        self.assertEqual(response.data["total_price"], "1000.00")
        self.assertEqual(response.data["deposit_amount"], 1000)
        self.assertTrue(response.data["can_edit"])

    def test_customer_cannot_edit_booking_with_active_mpesa_prompt(self):
        booking = self.book(self.customer_one, "09:00")
        appointment = Appointment.objects.get(pk=booking.data["id"])
        MpesaPayment.objects.create(
            appointment=appointment,
            phone_number="254710307558",
            amount=1750,
            status=MpesaPayment.Status.PENDING,
            expires_at=timezone.now() + timedelta(minutes=5),
        )
        self.client.force_authenticate(self.customer_one)

        response = self.client.patch(
            f"/api/appointments/{booking.data['id']}/",
            {"start_time": "10:00"},
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("can no longer be edited", str(response.data))

    def test_editing_confirmed_booking_returns_it_to_pending_for_admin_approval(self):
        booking = self.book(self.customer_one, "09:00")
        Appointment.objects.filter(pk=booking.data["id"]).update(
            booking_status=Appointment.Status.CONFIRMED
        )
        MpesaPayment.objects.create(
            appointment_id=booking.data["id"],
            phone_number="254710307558",
            amount=1750,
            status=MpesaPayment.Status.PAID,
            expires_at=timezone.now() + timedelta(minutes=5),
        )
        self.client.force_authenticate(self.customer_one)

        response = self.client.patch(
            f"/api/appointments/{booking.data['id']}/",
            {"start_time": "10:00"},
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["booking_status"], Appointment.Status.PENDING)
        self.assertTrue(response.data["can_edit"])

    def test_customer_can_edit_pending_booking_with_paid_or_review_payment(self):
        payment_cases = (
            (MpesaPayment.Status.PAID, "09:00", "10:00"),
            (MpesaPayment.Status.REVIEW, "12:00", "14:00"),
        )
        for payment_status, start_time, updated_time in payment_cases:
            with self.subTest(payment_status=payment_status):
                booking = self.book(self.customer_one, start_time)
                appointment = Appointment.objects.get(pk=booking.data["id"])
                MpesaPayment.objects.create(
                    appointment=appointment,
                    phone_number="254710307558",
                    amount=1750,
                    status=payment_status,
                    expires_at=timezone.now() + timedelta(minutes=5),
                )
                self.client.force_authenticate(self.customer_one)

                response = self.client.patch(
                    f"/api/appointments/{booking.data['id']}/",
                    {"start_time": updated_time},
                    format="json",
                )

                self.assertEqual(response.status_code, 200, str(response.data))
                self.assertEqual(response.data["start_time"], f"{updated_time}:00")
                self.assertTrue(response.data["can_edit"])

    def test_customer_can_edit_booking_after_submitting_deposit_proof(self):
        booking = self.book(self.customer_one, "09:00")
        appointment = Appointment.objects.get(pk=booking.data["id"])
        DepositProof.objects.create(
            appointment=appointment,
            amount_paid=1750,
            transaction_code="EDITPROOF1",
        )
        self.client.force_authenticate(self.customer_one)

        response = self.client.patch(
            f"/api/appointments/{booking.data['id']}/",
            {"start_time": "10:00"},
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["start_time"], "10:00:00")
        self.assertTrue(response.data["can_edit"])

    def test_customer_cannot_edit_booking_into_overlapping_time(self):
        booking = self.book(self.customer_one, "09:00")
        self.assertEqual(self.book(self.customer_two, "11:00").status_code, 201)
        self.client.force_authenticate(self.customer_one)

        response = self.client.patch(
            f"/api/appointments/{booking.data['id']}/",
            {"start_time": "11:30"},
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("overlaps another appointment", str(response.data))

    @override_settings(EMAIL_HOST="", DEFAULT_FROM_EMAIL="")
    def test_admin_cannot_confirm_booking_without_paid_deposit(self):
        booking = self.book(self.customer_one, "09:00")
        admin = User.objects.create_user(
            username="admin@example.com",
            email="admin@example.com",
            password="AdminPass123!",
            full_name="Admin",
            role=User.Role.ADMIN,
        )
        self.client.force_authenticate(admin)

        response = self.client.patch(
            f"/api/appointments/{booking.data['id']}/",
            {"booking_status": "confirmed"},
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("deposit must be paid", str(response.data))

    def test_customer_can_archive_cancelled_appointment_without_removing_admin_records(self):
        booking = self.book(self.customer_one, "09:00")
        appointment = Appointment.objects.get(pk=booking.data["id"])
        appointment.booking_status = Appointment.Status.CANCELLED
        appointment.save(update_fields=["booking_status"])
        payment = MpesaPayment.objects.create(
            appointment=appointment,
            phone_number="254710307558",
            amount=1750,
            status=MpesaPayment.Status.PAID,
            expires_at=timezone.now() + timedelta(minutes=15),
        )
        proof = DepositProof.objects.create(
            appointment=appointment,
            amount_paid=1750,
            transaction_code="ARCHIVE123",
            status=DepositProof.Status.VERIFIED,
        )

        self.client.force_authenticate(self.customer_one)
        archived = self.client.delete(
            f"/api/appointments/{appointment.pk}/archive/"
        )

        self.assertEqual(archived.status_code, 204)
        customer_bookings = self.client.get("/api/appointments/")
        self.assertNotIn(
            appointment.pk,
            [item["id"] for item in customer_bookings.data["results"]],
        )
        self.assertTrue(MpesaPayment.objects.filter(pk=payment.pk).exists())
        self.assertTrue(DepositProof.objects.filter(pk=proof.pk).exists())

        admin = User.objects.create_user(
            username="archive-admin@example.com",
            email="archive-admin@example.com",
            password="AdminPass123!",
            full_name="Admin",
            role=User.Role.ADMIN,
        )
        self.client.force_authenticate(admin)
        admin_bookings = self.client.get("/api/appointments/")
        self.assertIn(
            appointment.pk,
            [item["id"] for item in admin_bookings.data["results"]],
        )

    def test_only_owners_can_archive_cancelled_bookings_and_active_bookings_stay_visible(self):
        active_booking = self.book(self.customer_one, "09:00")
        self.client.force_authenticate(self.customer_one)
        active_archive = self.client.delete(
            f"/api/appointments/{active_booking.data['id']}/archive/"
        )
        self.assertEqual(active_archive.status_code, 400)

        cancelled_booking = self.book(self.customer_two, "10:00")
        Appointment.objects.filter(pk=cancelled_booking.data["id"]).update(
            booking_status=Appointment.Status.CANCELLED
        )
        self.client.force_authenticate(self.customer_one)
        another_customers_booking = self.client.delete(
            f"/api/appointments/{cancelled_booking.data['id']}/archive/"
        )
        self.assertEqual(another_customers_booking.status_code, 404)

    def test_standard_delete_does_not_permanently_remove_appointments(self):
        booking = self.book(self.customer_one, "09:00")
        self.client.force_authenticate(self.customer_one)

        response = self.client.delete(f"/api/appointments/{booking.data['id']}/")

        self.assertEqual(response.status_code, 405)
        self.assertTrue(Appointment.objects.filter(pk=booking.data["id"]).exists())

    @override_settings(EMAIL_HOST="", DEFAULT_FROM_EMAIL="")
    def test_admin_can_confirm_after_customer_selected_deposit_is_paid(self):
        booking = self.book(self.customer_one, "09:00", deposit_amount=1)
        appointment = Appointment.objects.get(pk=booking.data["id"])
        MpesaPayment.objects.create(
            appointment=appointment,
            phone_number="254710307558",
            amount=1,
            status=MpesaPayment.Status.PAID,
            expires_at=timezone.now() + timedelta(minutes=15),
        )
        admin = User.objects.create_user(
            username="admin@example.com",
            email="admin@example.com",
            password="AdminPass123!",
            full_name="Admin",
            role=User.Role.ADMIN,
        )
        self.client.force_authenticate(admin)

        response = self.client.patch(
            f"/api/appointments/{booking.data['id']}/",
            {"booking_status": "confirmed"},
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["booking_status"], "confirmed")

    def test_admin_booking_list_includes_the_customer_selected_stylist(self):
        booking = self.book(self.customer_one, "09:00")
        self.assertEqual(booking.status_code, 201)
        admin = User.objects.create_user(
            username="admin@example.com",
            email="admin@example.com",
            password="AdminPass123!",
            full_name="Admin",
            role=User.Role.ADMIN,
        )
        self.client.force_authenticate(admin)

        response = self.client.get("/api/appointments/")

        self.assertEqual(response.status_code, 200)
        listed_booking = next(
            item for item in response.data["results"] if item["id"] == booking.data["id"]
        )
        self.assertEqual(listed_booking["stylist_name"], self.stylist.full_name)
        self.assertIsNone(listed_booking["deposit_paid_amount"])
        self.assertIsNone(listed_booking["deposit_paid_at"])

    def test_customer_must_select_and_booking_records_cancellation_reason(self):
        booking = self.book(self.customer_one, "09:00")
        self.assertEqual(booking.status_code, 201)
        cancel_url = f"/api/appointments/{booking.data['id']}/cancel/"

        missing_reason = self.client.patch(cancel_url, {}, format="json")
        self.assertEqual(missing_reason.status_code, 400)
        self.assertEqual(
            missing_reason.data["cancellation_reason"],
            "Select a valid cancellation reason.",
        )

        valid_cancellation = self.client.patch(
            cancel_url,
            {"cancellation_reason": "schedule_change"},
            format="json",
        )
        self.assertEqual(valid_cancellation.status_code, 200)
        self.assertEqual(valid_cancellation.data["booking_status"], "cancelled")
        self.assertEqual(valid_cancellation.data["cancellation_reason"], "schedule_change")
        self.assertIsNone(valid_cancellation.data["refund_request"])

        admin = User.objects.create_user(
            username="admin@example.com",
            email="admin@example.com",
            password="AdminPass123!",
            full_name="Admin",
            role=User.Role.ADMIN,
        )
        self.client.force_authenticate(admin)
        change_status = self.client.patch(
            f"/api/appointments/{booking.data['id']}/",
            {"booking_status": "confirmed"},
            format="json",
        )
        self.assertEqual(change_status.status_code, 400)
        self.assertIn("must remain cancelled", str(change_status.data))

        booking_record = self.client.get(f"/api/appointments/{booking.data['id']}/")
        self.assertEqual(booking_record.data["booking_status"], "cancelled")

    def test_cancelling_paid_confirmed_booking_creates_refund_request_without_paying_it(self):
        booking = self.book(self.customer_one, "09:00")
        appointment = Appointment.objects.get(pk=booking.data["id"])
        MpesaPayment.objects.create(
            appointment=appointment,
            phone_number="254710307558",
            amount=1750,
            status=MpesaPayment.Status.PAID,
            expires_at=timezone.now() + timedelta(minutes=5),
        )
        Appointment.objects.filter(pk=appointment.pk).update(
            booking_status=Appointment.Status.CONFIRMED
        )

        response = self.client.patch(
            f"/api/appointments/{appointment.pk}/cancel/",
            {"cancellation_reason": "schedule_change"},
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["booking_status"], Appointment.Status.CANCELLED)
        self.assertEqual(
            response.data["refund_request"]["status"],
            RefundRequest.Status.PENDING,
        )
        self.assertEqual(response.data["refund_request"]["amount_requested"], 1750)
        self.assertEqual(response.data["refund_request"]["amount_refunded"], 0)
        self.assertEqual(response.data["refund_request"]["refund_reference"], "")
        archive_while_pending = self.client.delete(
            f"/api/appointments/{appointment.pk}/archive/"
        )
        self.assertEqual(archive_while_pending.status_code, 400)
        self.assertIn("until the refund request is resolved", archive_while_pending.data["detail"])

    def test_cancelling_booking_with_unreviewed_proof_creates_refund_request(self):
        booking = self.book(self.customer_one, "09:00")
        appointment = Appointment.objects.get(pk=booking.data["id"])
        DepositProof.objects.create(
            appointment=appointment,
            amount_paid=1200,
            transaction_code="PROOFCODE123",
        )

        response = self.client.patch(
            f"/api/appointments/{appointment.pk}/cancel/",
            {"cancellation_reason": "personal"},
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.data["refund_request"]["status"],
            RefundRequest.Status.PENDING,
        )
        self.assertEqual(response.data["refund_request"]["amount_requested"], 1200)

    def test_cancelling_booking_with_active_mpesa_prompt_creates_review_request(self):
        booking = self.book(self.customer_one, "09:00")
        appointment = Appointment.objects.get(pk=booking.data["id"])
        MpesaPayment.objects.create(
            appointment=appointment,
            phone_number="254710307558",
            amount=1500,
            status=MpesaPayment.Status.PENDING,
            expires_at=timezone.now() + timedelta(minutes=5),
        )

        response = self.client.patch(
            f"/api/appointments/{appointment.pk}/cancel/",
            {"cancellation_reason": "personal"},
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["refund_request"]["amount_requested"], 1500)
        self.assertEqual(
            response.data["refund_request"]["status"],
            RefundRequest.Status.PENDING,
        )

    def test_admin_can_approve_and_record_manual_refund(self):
        booking = self.book(self.customer_one, "09:00")
        appointment = Appointment.objects.get(pk=booking.data["id"])
        MpesaPayment.objects.create(
            appointment=appointment,
            phone_number="254710307558",
            amount=1750,
            status=MpesaPayment.Status.PAID,
            expires_at=timezone.now() + timedelta(minutes=5),
        )
        cancelled = self.client.patch(
            f"/api/appointments/{appointment.pk}/cancel/",
            {"cancellation_reason": "schedule_change"},
            format="json",
        )
        self.assertEqual(cancelled.status_code, 200)

        admin = User.objects.create_user(
            username="refund-admin@example.com",
            email="refund-admin@example.com",
            password="AdminPass123!",
            full_name="Refund Admin",
            role=User.Role.ADMIN,
        )
        self.client.force_authenticate(admin)
        endpoint = f"/api/appointments/{appointment.pk}/review-refund/"
        approved = self.client.post(
            endpoint,
            {"action": "approve", "admin_note": "Approved for refund."},
            format="json",
        )

        self.assertEqual(approved.status_code, 200)
        self.assertEqual(
            approved.data["refund_request"]["status"],
            RefundRequest.Status.APPROVED,
        )

        recorded = self.client.post(
            endpoint,
            {
                "action": "record_refund",
                "amount_refunded": 1500,
                "refund_reference": "RFD1234567",
            },
            format="json",
        )

        self.assertEqual(recorded.status_code, 200)
        refund = recorded.data["refund_request"]
        self.assertEqual(refund["status"], RefundRequest.Status.REFUNDED)
        self.assertEqual(refund["amount_refunded"], 1500)
        self.assertEqual(refund["refund_reference"], "RFD1234567")
        self.assertEqual(refund["processed_by_name"], admin.full_name)
        self.assertIsNotNone(refund["processed_at"])
        self.client.force_authenticate(self.customer_one)
        archive_after_refund = self.client.delete(
            f"/api/appointments/{appointment.pk}/archive/"
        )
        self.assertEqual(archive_after_refund.status_code, 204)

    def test_customer_cannot_review_refund_or_record_excess_amount(self):
        booking = self.book(self.customer_one, "09:00")
        appointment = Appointment.objects.get(pk=booking.data["id"])
        MpesaPayment.objects.create(
            appointment=appointment,
            phone_number="254710307558",
            amount=1750,
            status=MpesaPayment.Status.PAID,
            expires_at=timezone.now() + timedelta(minutes=5),
        )
        self.client.patch(
            f"/api/appointments/{appointment.pk}/cancel/",
            {"cancellation_reason": "schedule_change"},
            format="json",
        )
        endpoint = f"/api/appointments/{appointment.pk}/review-refund/"
        forbidden = self.client.post(endpoint, {"action": "approve"}, format="json")
        self.assertEqual(forbidden.status_code, 403)

        admin = User.objects.create_user(
            username="refund-review-admin@example.com",
            email="refund-review-admin@example.com",
            password="AdminPass123!",
            full_name="Refund Review Admin",
            role=User.Role.ADMIN,
        )
        self.client.force_authenticate(admin)
        self.client.post(endpoint, {"action": "approve"}, format="json")
        excess_refund = self.client.post(
            endpoint,
            {
                "action": "record_refund",
                "amount_refunded": 1751,
                "refund_reference": "RFD1234567",
            },
            format="json",
        )
        self.assertEqual(excess_refund.status_code, 400)
        self.assertIn("amount_refunded", excess_refund.data)


@override_settings(
    EMAIL_HOST="smtp.test",
    EMAIL_PORT=587,
    EMAIL_HOST_USER="mailer@example.com",
    EMAIL_HOST_PASSWORD="test-password",
    EMAIL_USE_TLS=True,
    EMAIL_USE_SSL=False,
    EMAIL_TIMEOUT=10,
    DEFAULT_FROM_EMAIL="Luxe Hair Studio <no-reply@example.com>",
    MPESA_CONSUMER_KEY="",
    MPESA_CONSUMER_SECRET="",
    MPESA_SHORTCODE="",
    MPESA_PASSKEY="",
    MPESA_CALLBACK_URL="",
    MPESA_CALLBACK_TOKEN="",
)
class AppointmentConfirmationEmailTests(APITestCase):
    def setUp(self):
        self.customer = User.objects.create_user(
            username="email-customer@example.com",
            email="email-customer@example.com",
            password="CustomerPass123!",
            full_name="Email Customer",
        )
        self.admin = User.objects.create_user(
            username="email-admin@example.com",
            email="email-admin@example.com",
            password="AdminPass123!",
            full_name="Admin",
            role=User.Role.ADMIN,
        )
        category = HairstyleCategory.objects.create(category_name="Braids")
        hairstyle = Hairstyle.objects.create(
            category=category,
            hairstyle_name="Knotless Braids",
            description="Protective braids.",
            price="3500.00",
            duration_minutes=60,
            is_available=True,
        )
        stylist = Stylist.objects.create(full_name="Amina Stylist", is_active=True)
        self.appointment_date = date.today() + timedelta(days=7)

        self.client.force_authenticate(self.customer)
        booking = self.client.post(
            "/api/appointments/",
            {
                "hairstyle": hairstyle.id,
                "stylist": stylist.id,
                "appointment_date": self.appointment_date.isoformat(),
                "start_time": "10:00",
                "requested_deposit_amount": 1750,
                "payment_phone_number": "0710307558",
            },
            format="json",
        )
        self.assertEqual(booking.status_code, 201)
        self.appointment_id = booking.data["id"]

    def pay_deposit(self):
        appointment = Appointment.objects.get(pk=self.appointment_id)
        MpesaPayment.objects.create(
            appointment=appointment,
            phone_number="254710307558",
            amount=1750,
            status=MpesaPayment.Status.PAID,
            expires_at=timezone.now() + timedelta(minutes=15),
        )

    def confirm_appointment(self):
        self.client.force_authenticate(self.admin)
        return self.client.patch(
            f"/api/appointments/{self.appointment_id}/",
            {"booking_status": "confirmed"},
            format="json",
        )

    @patch("appointments.notifications.send_mail", return_value=1)
    def test_admin_confirmation_emails_appointment_details_once(self, send_email):
        self.pay_deposit()
        response = self.confirm_appointment()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["email_notification"]["status"], "accepted")
        self.assertEqual(send_email.call_args.kwargs["recipient_list"], [self.customer.email])
        email_body = send_email.call_args.kwargs["message"]
        self.assertIn(self.appointment_date.strftime("%A, %d %B %Y"), email_body)
        self.assertIn("10:00 AM", email_body)
        self.assertIn("Amina Stylist", email_body)
        self.assertIn("Knotless Braids", email_body)

        repeated_confirmation = self.confirm_appointment()
        self.assertEqual(repeated_confirmation.status_code, 200)
        send_email.assert_called_once()

    @patch(
        "appointments.notifications.send_mail",
        side_effect=smtplib.SMTPAuthenticationError(535, b"authentication failed"),
    )
    def test_smtp_failure_does_not_undo_booking_confirmation(self, send_email):
        self.pay_deposit()
        with self.assertLogs("appointments.notifications", level="ERROR"):
            response = self.confirm_appointment()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["booking_status"], "confirmed")
        self.assertEqual(response.data["email_notification"]["status"], "failed")
        self.assertEqual(
            self.client.get(f"/api/appointments/{self.appointment_id}/").data["booking_status"],
            "confirmed",
        )

    @override_settings(EMAIL_HOST="", DEFAULT_FROM_EMAIL="")
    @patch("appointments.notifications.send_mail")
    def test_missing_smtp_configuration_is_reported(self, send_email):
        self.pay_deposit()
        with self.assertLogs("appointments.notifications", level="ERROR"):
            response = self.confirm_appointment()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["email_notification"]["status"], "not_sent")
        send_email.assert_not_called()

    def test_admin_cannot_complete_until_remaining_balance_is_recorded(self):
        self.pay_deposit()
        confirmed = self.confirm_appointment()
        self.assertEqual(confirmed.status_code, 200)

        response = self.client.patch(
            f"/api/appointments/{self.appointment_id}/",
            {"booking_status": "completed"},
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("Record the remaining balance as paid", str(response.data))
        self.assertEqual(
            Appointment.objects.get(pk=self.appointment_id).booking_status,
            Appointment.Status.CONFIRMED,
        )

    @patch("appointments.notifications.send_mail", return_value=1)
    def test_admin_records_balance_before_completion_and_customer_sees_full_payment(
        self, _send_email
    ):
        self.pay_deposit()
        self.assertEqual(self.confirm_appointment().status_code, 200)

        recorded = self.client.post(
            f"/api/appointments/{self.appointment_id}/record-balance-payment/",
            {},
            format="json",
        )

        self.assertEqual(recorded.status_code, 200)
        self.assertEqual(recorded.data["balance_paid_amount"], "1750.00")
        self.assertEqual(recorded.data["balance_paid_by_name"], self.admin.full_name)
        self.assertEqual(recorded.data["balance_due_amount"], Decimal("0.00"))
        self.assertTrue(recorded.data["is_fully_paid"])
        self.assertIsNotNone(recorded.data["balance_paid_at"])

        completed = self.client.patch(
            f"/api/appointments/{self.appointment_id}/",
            {"booking_status": "completed"},
            format="json",
        )
        self.assertEqual(completed.status_code, 200)
        self.assertEqual(completed.data["booking_status"], Appointment.Status.COMPLETED)

        self.client.force_authenticate(self.customer)
        customer_booking = self.client.get(f"/api/appointments/{self.appointment_id}/")
        self.assertEqual(customer_booking.status_code, 200)
        self.assertTrue(customer_booking.data["is_fully_paid"])
        self.assertEqual(customer_booking.data["balance_paid_amount"], "1750.00")
        self.assertIsNotNone(customer_booking.data["balance_paid_at"])

    def test_only_admin_can_record_balance_payment(self):
        self.pay_deposit()
        self.confirm_appointment()
        self.client.force_authenticate(self.customer)

        response = self.client.post(
            f"/api/appointments/{self.appointment_id}/record-balance-payment/",
            {},
            format="json",
        )

        self.assertEqual(response.status_code, 403)

    def test_customer_cannot_confirm_own_appointment(self):
        response = self.client.patch(
            f"/api/appointments/{self.appointment_id}/",
            {"booking_status": "confirmed"},
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("Only admins can change booking status.", str(response.data))

    @patch("appointments.notifications.send_mail", return_value=1)
    def test_admin_can_resend_email_for_an_already_confirmed_appointment(self, send_email):
        Appointment.objects.filter(pk=self.appointment_id).update(
            booking_status=Appointment.Status.CONFIRMED
        )
        self.client.force_authenticate(self.admin)

        response = self.client.post(
            f"/api/appointments/{self.appointment_id}/resend-confirmation-email/"
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["email_notification"]["status"], "accepted")
        send_email.assert_called_once()

    @patch("appointments.notifications.send_mail")
    def test_resend_email_requires_an_admin_and_a_confirmed_appointment(self, send_email):
        response = self.client.post(
            f"/api/appointments/{self.appointment_id}/resend-confirmation-email/"
        )
        self.assertEqual(response.status_code, 403)

        self.client.force_authenticate(self.admin)
        response = self.client.post(
            f"/api/appointments/{self.appointment_id}/resend-confirmation-email/"
        )

        self.assertEqual(response.status_code, 400)
        send_email.assert_not_called()


@override_settings(
    MPESA_CALLBACK_TOKEN="callback-secret",
    MPESA_COUNTRY_CODE="254",
    MPESA_PAYMENT_HOLD_MINUTES=15,
    MPESA_CONSUMER_KEY="",
    MPESA_CONSUMER_SECRET="",
    MPESA_SHORTCODE="",
    MPESA_PASSKEY="",
    MPESA_CALLBACK_URL="",
)
class MpesaPaymentTests(APITestCase):
    def setUp(self):
        self.customer = User.objects.create_user(
            username="mpesa-customer@example.com",
            email="mpesa-customer@example.com",
            password="CustomerPass123!",
            full_name="M-Pesa Customer",
        )
        category = HairstyleCategory.objects.create(category_name="Braids")
        hairstyle = Hairstyle.objects.create(
            category=category,
            hairstyle_name="Knotless Braids",
            description="Protective braids.",
            price="3500.00",
            duration_minutes=60,
            is_available=True,
        )
        stylist = Stylist.objects.create(full_name="Amina Stylist", is_active=True)
        self.appointment = Appointment.objects.create(
            customer=self.customer,
            hairstyle=hairstyle,
            stylist=stylist,
            appointment_date=date.today() + timedelta(days=7),
            start_time="10:00",
            end_time="11:00",
            total_price=Decimal("3500.00"),
            deposit_amount=1750,
        )

    def make_payment(self, **overrides):
        values = {
            "appointment": self.appointment,
            "phone_number": "254710307558",
            "amount": 1750,
            "expires_at": timezone.now() + timedelta(minutes=15),
            "checkout_request_id": "checkout-123",
        }
        values.update(overrides)
        return MpesaPayment.objects.create(**values)

    def make_admin(self):
        return User.objects.create_user(
            username="deposit-admin@example.com",
            email="deposit-admin@example.com",
            password="AdminPass123!",
            full_name="Deposit Admin",
            role=User.Role.ADMIN,
        )

    def submit_proof(self, data):
        data = {"amount_paid": self.appointment.deposit_amount, **data}
        self.client.force_authenticate(self.customer)
        return self.client.post(
            f"/api/appointments/{self.appointment.pk}/submit-deposit-proof/",
            data,
            format="multipart",
        )

    def test_customer_can_submit_transaction_code_without_marking_payment_paid(self):
        response = self.submit_proof({"transaction_code": "qwe1234567"})

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["deposit_proof"]["status"], DepositProof.Status.PENDING)
        self.assertEqual(response.data["deposit_proof"]["transaction_code"], "QWE1234567")
        self.assertFalse(
            self.appointment.mpesa_payments.filter(status=MpesaPayment.Status.PAID).exists()
        )

    def test_customer_must_submit_a_code_or_screenshot(self):
        response = self.submit_proof({})

        self.assertEqual(response.status_code, 400)
        self.assertIn("Enter a transaction code or attach a screenshot", str(response.data))

    def test_customer_cannot_report_more_than_the_service_price(self):
        response = self.submit_proof({
            "transaction_code": "QWE1234567",
            "amount_paid": 3501,
        })

        self.assertEqual(response.status_code, 400)
        self.assertIn("amount_paid", response.data)

    def test_customer_can_submit_private_screenshot_and_only_owner_or_admin_can_view(self):
        image_bytes = BytesIO()
        Image.new("RGB", (2, 2), color="white").save(image_bytes, format="PNG")
        upload = SimpleUploadedFile(
            "receipt.png", image_bytes.getvalue(), content_type="image/png"
        )
        storage = DepositProof._meta.get_field("screenshot").storage
        original_location = storage.location
        other_customer = User.objects.create_user(
            username="another-customer@example.com",
            email="another-customer@example.com",
            password="CustomerPass123!",
            full_name="Another Customer",
        )
        try:
            with tempfile.TemporaryDirectory() as private_directory:
                storage.location = private_directory
                submitted = self.submit_proof({"screenshot": upload})
                self.assertEqual(submitted.status_code, 201)
                self.assertTrue(submitted.data["deposit_proof"]["has_screenshot"])
                proof = DepositProof.objects.get(appointment=self.appointment)

                image_url = (
                    f"/api/appointments/{self.appointment.pk}/deposit-proof-image/"
                )
                self.client.force_authenticate(other_customer)
                self.assertEqual(self.client.get(image_url).status_code, 404)

                self.client.force_authenticate(self.make_admin())
                self.assertEqual(
                    self.client.get(f"/media/{proof.screenshot.name}").status_code,
                    404,
                )
                image_response = self.client.get(image_url)
                self.assertEqual(image_response.status_code, 200)
                self.assertEqual(
                    b"".join(image_response.streaming_content)[:8],
                    b"\x89PNG\r\n\x1a\n",
                )
                self.assertEqual(
                    image_response["Cache-Control"],
                    "private, no-store",
                )
        finally:
            storage.location = original_location

    def test_screenshot_size_limit_is_enforced_before_image_processing(self):
        oversized_upload = SimpleUploadedFile(
            "receipt.png",
            b"x" * (5 * 1024 * 1024 + 1),
            content_type="image/png",
        )

        response = self.submit_proof({"screenshot": oversized_upload})

        self.assertEqual(response.status_code, 400)
        self.assertIn("5 MB or smaller", str(response.data))

    @patch(
        "appointments.views.send_confirmation_email",
        return_value={"status": "accepted", "detail": "Confirmation sent."},
    )
    def test_admin_verification_records_paid_deposit_and_unlocks_confirmation(
        self, _send_email
    ):
        self.assertEqual(
            self.submit_proof({
                "transaction_code": "QWE1234567",
                "amount_paid": 1000,
            }).status_code,
            201,
        )
        self.client.force_authenticate(self.make_admin())

        verified = self.client.post(
            f"/api/appointments/{self.appointment.pk}/verify-deposit-proof/",
            {},
            format="json",
        )

        self.assertEqual(verified.status_code, 200)
        self.assertEqual(verified.data["deposit_status"], MpesaPayment.Status.PAID)
        self.assertEqual(verified.data["deposit_paid_amount"], 1000)
        self.assertEqual(verified.data["deposit_paid_at_label"], "Admin verified at")
        self.assertEqual(verified.data["deposit_receipt_number"], "QWE1234567")
        self.assertEqual(
            DepositProof.objects.get(appointment=self.appointment).status,
            DepositProof.Status.VERIFIED,
        )
        confirmed = self.client.patch(
            f"/api/appointments/{self.appointment.pk}/",
            {"booking_status": "confirmed"},
            format="json",
        )
        self.assertEqual(confirmed.status_code, 200)
        self.assertEqual(confirmed.data["booking_status"], Appointment.Status.CONFIRMED)

    def test_rejected_proof_does_not_mark_paid_and_customer_can_resubmit(self):
        self.assertEqual(
            self.submit_proof({"transaction_code": "QWE1234567"}).status_code,
            201,
        )
        self.client.force_authenticate(self.make_admin())
        rejected = self.client.post(
            f"/api/appointments/{self.appointment.pk}/reject-deposit-proof/",
            {"note": "The transaction could not be found."},
            format="json",
        )
        self.assertEqual(rejected.status_code, 200)
        self.assertEqual(rejected.data["deposit_proof"]["status"], DepositProof.Status.REJECTED)
        self.assertFalse(
            self.appointment.mpesa_payments.filter(status=MpesaPayment.Status.PAID).exists()
        )

        resubmitted = self.submit_proof({"transaction_code": "ABC7654321"})
        self.assertEqual(resubmitted.status_code, 201)
        self.assertEqual(resubmitted.data["deposit_proof"]["status"], DepositProof.Status.PENDING)

    def test_only_admin_can_verify_submitted_proof(self):
        self.submit_proof({"transaction_code": "QWE1234567"})

        response = self.client.post(
            f"/api/appointments/{self.appointment.pk}/verify-deposit-proof/",
            {},
            format="json",
        )

        self.assertEqual(response.status_code, 403)
        self.assertFalse(
            self.appointment.mpesa_payments.filter(status=MpesaPayment.Status.PAID).exists()
        )

    def callback(
        self,
        *,
        token="callback-secret",
        result_code=0,
        result_description="Completed",
        items=None,
        trailing_slash=True,
    ):
        if items is None:
            items = [
                {"Name": "Amount", "Value": 1750},
                {"Name": "MpesaReceiptNumber", "Value": "QWE1234567"},
                {"Name": "PhoneNumber", "Value": 254710307558},
            ]
        return self.client.post(
            f"/api/payments/mpesa/callback/{token}{'/' if trailing_slash else ''}",
            data=json.dumps({
                "Body": {
                    "stkCallback": {
                        "CheckoutRequestID": "checkout-123",
                        "ResultCode": result_code,
                        "ResultDesc": result_description,
                        "CallbackMetadata": {"Item": items},
                    }
                }
            }),
            content_type="application/json",
        )

    def test_phone_number_is_normalized_to_country_code(self):
        self.assertEqual(normalize_mpesa_phone("0710 307 558"), "254710307558")
        self.assertEqual(normalize_mpesa_phone("+254710307558"), "254710307558")

        with self.assertRaises(ValueError):
            normalize_mpesa_phone("not a phone")

    def test_missing_daraja_settings_are_reported_by_name(self):
        result = initiate_mpesa_payment(self.appointment, "0710307558")

        self.assertEqual(result["status"], "not_configured")
        self.assertIn("MPESA_CONSUMER_KEY", result["detail"])
        self.assertIn("MPESA_PASSKEY", result["detail"])

    @override_settings(
        MPESA_ENVIRONMENT="sandbox",
        MPESA_CONSUMER_KEY="consumer-key",
        MPESA_CONSUMER_SECRET="consumer-secret",
        MPESA_SHORTCODE="174379",
        MPESA_PASSKEY="passkey",
        MPESA_CALLBACK_TOKEN="callback-secret",
        MPESA_CALLBACK_URL="https://example.com/wrong-route/",
    )
    def test_invalid_callback_route_prevents_stk_push(self):
        result = initiate_mpesa_payment(self.appointment, "0710307558")

        self.assertEqual(result["status"], "not_configured")
        self.assertIn("MPESA_CALLBACK_URL", result["detail"])
        self.assertFalse(MpesaPayment.objects.filter(appointment=self.appointment).exists())

    @patch(
        "appointments.views.initiate_mpesa_payment",
        return_value={"status": "pending", "detail": "Prompt sent."},
    )
    def test_customer_can_retry_with_a_corrected_phone_number(self, initiate_payment):
        self.make_payment(status=MpesaPayment.Status.FAILED)
        self.client.force_authenticate(self.customer)

        response = self.client.post(
            f"/api/appointments/{self.appointment.pk}/initiate-mpesa-payment/",
            {"phone_number": "0712345678"},
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["mpesa_payment"]["status"], "pending")
        initiate_payment.assert_called_once_with(self.appointment, "0712345678")

    @override_settings(
        MPESA_ENVIRONMENT="sandbox",
        MPESA_CONSUMER_KEY="consumer-key",
        MPESA_CONSUMER_SECRET="consumer-secret",
        MPESA_SHORTCODE="174379",
        MPESA_PASSKEY="passkey",
        MPESA_CALLBACK_TOKEN="callback-secret",
        MPESA_CALLBACK_URL="https://example.com/api/payments/mpesa/callback/callback-secret/",
        MPESA_PAYMENT_HOLD_MINUTES=15,
    )
    @patch("appointments.mpesa.requests.post")
    @patch("appointments.mpesa.requests.get")
    def test_customer_can_retry_failed_payment_after_expiry_when_slot_is_free(
        self, get_request, post_request
    ):
        expired_at = timezone.now() - timedelta(minutes=16)
        Appointment.objects.filter(pk=self.appointment.pk).update(created_at=expired_at)
        self.make_payment(
            status=MpesaPayment.Status.FAILED,
            expires_at=expired_at,
            checkout_request_id="old-checkout",
        )
        self.client.force_authenticate(self.customer)
        booking = self.client.get(f"/api/appointments/{self.appointment.pk}/")
        self.assertEqual(booking.data["deposit_status"], MpesaPayment.Status.FAILED)

        oauth_response = Mock()
        oauth_response.json.return_value = {"access_token": "access-token"}
        stk_response = Mock()
        stk_response.json.return_value = {
            "ResponseCode": "0",
            "CheckoutRequestID": "retry-checkout",
            "MerchantRequestID": "retry-merchant",
            "ResponseDescription": "Prompt sent",
        }
        get_request.return_value = oauth_response
        post_request.return_value = stk_response

        result = initiate_mpesa_payment(self.appointment, "0710307558")

        self.assertEqual(result["status"], "pending")
        self.appointment.refresh_from_db()
        retry = MpesaPayment.objects.get(checkout_request_id="retry-checkout")
        self.assertGreater(
            self.appointment.deposit_hold_expires_at,
            timezone.now() + timedelta(minutes=14),
        )
        self.assertEqual(retry.expires_at, self.appointment.deposit_hold_expires_at)
        self.assertTrue(
            slot_blocking_appointments(
                self.appointment.stylist, self.appointment.appointment_date
            ).filter(pk=self.appointment.pk).exists()
        )

    @override_settings(
        MPESA_ENVIRONMENT="sandbox",
        MPESA_CONSUMER_KEY="consumer-key",
        MPESA_CONSUMER_SECRET="consumer-secret",
        MPESA_SHORTCODE="174379",
        MPESA_PASSKEY="passkey",
        MPESA_CALLBACK_TOKEN="callback-secret",
        MPESA_CALLBACK_URL="https://example.com/api/payments/mpesa/callback/callback-secret/",
        MPESA_PAYMENT_HOLD_MINUTES=15,
    )
    @patch("appointments.mpesa.requests.post")
    @patch("appointments.mpesa.requests.get")
    def test_expired_failed_payment_cannot_retry_if_slot_was_rebooked(
        self, get_request, post_request
    ):
        expired_at = timezone.now() - timedelta(minutes=16)
        Appointment.objects.filter(pk=self.appointment.pk).update(created_at=expired_at)
        self.make_payment(
            status=MpesaPayment.Status.FAILED,
            expires_at=expired_at,
            checkout_request_id="old-checkout",
        )
        Appointment.objects.create(
            customer=self.customer,
            hairstyle=self.appointment.hairstyle,
            stylist=self.appointment.stylist,
            appointment_date=self.appointment.appointment_date,
            start_time="10:30",
            end_time="11:30",
            total_price=self.appointment.total_price,
            deposit_amount=1750,
            booking_status=Appointment.Status.CONFIRMED,
        )
        self.client.force_authenticate(self.customer)
        booking = self.client.get(f"/api/appointments/{self.appointment.pk}/")
        self.assertEqual(booking.data["deposit_status"], "expired")
        self.assertIn("no longer available", booking.data["deposit_status_detail"])

        result = initiate_mpesa_payment(self.appointment, "0710307558")

        self.assertEqual(result["status"], "slot_unavailable")
        self.assertEqual(MpesaPayment.objects.filter(appointment=self.appointment).count(), 1)
        get_request.assert_not_called()
        post_request.assert_not_called()

    def test_admin_can_verify_paid_deposit_receipt_and_phone(self):
        payment = self.make_payment(
            status=MpesaPayment.Status.PAID,
            receipt_number="QWE1234567",
            result_description="Payment completed.",
        )
        admin = User.objects.create_user(
            username="mpesa-admin@example.com",
            email="mpesa-admin@example.com",
            password="AdminPass123!",
            full_name="Admin",
            role=User.Role.ADMIN,
        )
        self.client.force_authenticate(admin)

        response = self.client.get("/api/appointments/")
        booking = next(
            item for item in response.data["results"]
            if item["id"] == self.appointment.pk
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(booking["deposit_status"], "paid")
        self.assertEqual(booking["deposit_receipt_number"], "QWE1234567")
        self.assertEqual(booking["deposit_phone_number"], "254710307558")
        self.assertEqual(booking["deposit_status_detail"], "Payment completed.")
        self.assertEqual(booking["deposit_paid_amount"], payment.amount)
        self.assertEqual(booking["deposit_paid_at"], payment.updated_at)
        self.assertEqual(booking["deposit_paid_at_label"], "Payment received at")

    @override_settings(
        MPESA_ENVIRONMENT="sandbox",
        MPESA_CONSUMER_KEY="consumer-key",
        MPESA_CONSUMER_SECRET="consumer-secret",
        MPESA_SHORTCODE="174379",
        MPESA_PASSKEY="passkey",
        MPESA_CALLBACK_TOKEN="callback-secret",
        MPESA_CALLBACK_URL="https://example.com/api/payments/mpesa/callback/callback-secret",
    )
    @patch("appointments.mpesa.requests.post")
    @patch("appointments.mpesa.requests.get")
    def test_stk_push_sends_calculated_amount_and_saves_checkout_reference(
        self, get_request, post_request
    ):
        oauth_response = Mock()
        oauth_response.json.return_value = {"access_token": "access-token"}
        stk_response = Mock()
        stk_response.json.return_value = {
            "ResponseCode": "0",
            "CheckoutRequestID": "checkout-123",
            "MerchantRequestID": "merchant-123",
            "ResponseDescription": "Prompt sent",
        }
        get_request.return_value = oauth_response
        post_request.return_value = stk_response
        self.appointment.deposit_amount = 1
        self.appointment.save(update_fields=["deposit_amount"])

        result = initiate_mpesa_payment(self.appointment, "0710307558")

        self.assertEqual(result["status"], "pending")
        self.assertEqual(post_request.call_args.kwargs["json"]["Amount"], 1)
        self.assertEqual(post_request.call_args.kwargs["json"]["PhoneNumber"], "254710307558")
        self.assertEqual(
            post_request.call_args.kwargs["json"]["CallBackURL"],
            "https://example.com/api/payments/mpesa/callback/callback-secret/",
        )
        payment = MpesaPayment.objects.get(appointment=self.appointment)
        self.assertEqual(payment.checkout_request_id, "checkout-123")

    @override_settings(
        MPESA_ENVIRONMENT="sandbox",
        MPESA_CONSUMER_KEY="consumer-key",
        MPESA_CONSUMER_SECRET="consumer-secret",
        MPESA_SHORTCODE="174379",
        MPESA_PASSKEY="passkey",
        MPESA_CALLBACK_TOKEN="callback-secret",
        MPESA_CALLBACK_URL="https://example.com/api/payments/mpesa/callback/callback-secret/",
    )
    @patch("appointments.mpesa.requests.post", side_effect=requests.Timeout)
    @patch("appointments.mpesa.requests.get")
    def test_uncertain_stk_push_result_requires_review_before_retry(
        self, get_request, _post_request
    ):
        oauth_response = Mock()
        oauth_response.json.return_value = {"access_token": "access-token"}
        get_request.return_value = oauth_response

        with self.assertLogs("appointments.mpesa", level="ERROR"):
            result = initiate_mpesa_payment(self.appointment, "0710307558")
        retry = initiate_mpesa_payment(self.appointment, "0710307558")

        self.assertEqual(result["status"], "review")
        self.assertEqual(retry["status"], "review")
        self.assertEqual(
            MpesaPayment.objects.get(appointment=self.appointment).status,
            MpesaPayment.Status.REVIEW,
        )

    def test_callback_requires_valid_token(self):
        self.make_payment()

        response = self.callback(token="incorrect-token")

        self.assertEqual(response.status_code, 403)
        self.assertEqual(
            MpesaPayment.objects.get(appointment=self.appointment).status,
            MpesaPayment.Status.PENDING,
        )

    def test_callback_accepts_existing_url_without_trailing_slash(self):
        self.make_payment()

        response = self.callback(trailing_slash=False)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            MpesaPayment.objects.get(appointment=self.appointment).status,
            MpesaPayment.Status.PAID,
        )

    def test_successful_callback_marks_payment_paid_and_is_idempotent(self):
        self.make_payment()

        response = self.callback()
        repeated_response = self.callback()

        payment = MpesaPayment.objects.get(appointment=self.appointment)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(repeated_response.status_code, 200)
        self.assertEqual(payment.status, MpesaPayment.Status.PAID)
        self.assertEqual(payment.receipt_number, "QWE1234567")

    def test_successful_callback_with_mismatched_amount_requires_review(self):
        self.make_payment()

        response = self.callback(items=[
            {"Name": "Amount", "Value": 1000},
            {"Name": "MpesaReceiptNumber", "Value": "QWE1234567"},
            {"Name": "PhoneNumber", "Value": 254710307558},
        ])

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            MpesaPayment.objects.get(appointment=self.appointment).status,
            MpesaPayment.Status.REVIEW,
        )
        self.client.force_authenticate(self.customer)
        booking = self.client.get(f"/api/appointments/{self.appointment.pk}/")
        self.assertEqual(booking.data["deposit_status"], MpesaPayment.Status.REVIEW)

    def test_successful_callback_after_slot_expiry_requires_review(self):
        self.make_payment(expires_at=timezone.now() - timedelta(minutes=1))
        Appointment.objects.filter(pk=self.appointment.pk).update(
            created_at=timezone.now() - timedelta(minutes=16)
        )

        response = self.callback()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            MpesaPayment.objects.get(appointment=self.appointment).status,
            MpesaPayment.Status.REVIEW,
        )
        self.client.force_authenticate(self.customer)
        booking = self.client.get(f"/api/appointments/{self.appointment.pk}/")
        self.assertEqual(booking.data["deposit_status"], MpesaPayment.Status.REVIEW)

    def test_non_success_callback_marks_payment_failed(self):
        self.make_payment()

        response = self.callback(result_code=1032)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            MpesaPayment.objects.get(appointment=self.appointment).status,
            MpesaPayment.Status.FAILED,
        )

    def test_customer_sees_wrong_pin_callback_description(self):
        self.make_payment()

        response = self.callback(
            result_code=2001,
            result_description="The initiator information is invalid.",
        )

        self.assertEqual(response.status_code, 200)
        payment = MpesaPayment.objects.get(appointment=self.appointment)
        self.assertEqual(payment.result_description, "The initiator information is invalid.")
        self.client.force_authenticate(self.customer)
        booking = self.client.get(f"/api/appointments/{self.appointment.pk}/")
        self.assertEqual(booking.data["deposit_status"], MpesaPayment.Status.FAILED)
        self.assertEqual(
            booking.data["deposit_status_detail"],
            "The M-Pesa PIN entered was incorrect. Check your PIN and retry the deposit.",
        )

    def test_customer_sees_insufficient_balance_callback_description(self):
        self.make_payment()

        response = self.callback(
            result_code=1,
            result_description="The balance is insufficient for the transaction.",
        )

        self.assertEqual(response.status_code, 200)
        self.client.force_authenticate(self.customer)
        booking = self.client.get(f"/api/appointments/{self.appointment.pk}/")
        self.assertEqual(booking.data["deposit_status"], MpesaPayment.Status.FAILED)
        self.assertEqual(
            booking.data["deposit_status_detail"],
            "Your M-Pesa balance is insufficient. Top up your account and retry the deposit.",
        )

# Create your tests here.
