from decimal import Decimal
from pathlib import Path
from uuid import uuid4

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower
from django.core.files.storage import FileSystemStorage
from django.utils.deconstruct import deconstructible

from hairstyles.models import Hairstyle
from stylists.models import Stylist


@deconstructible
class PrivateProofStorage(FileSystemStorage):
    def __init__(self):
        super().__init__(location=settings.PRIVATE_MEDIA_ROOT, base_url="/private/")

    def url(self, name):
        raise NotImplementedError("Private proof files require the authenticated image endpoint.")


private_proof_storage = PrivateProofStorage()


def deposit_proof_upload_path(instance, filename):
    extension = Path(filename).suffix.lower()
    return f"deposit-proofs/{instance.appointment_id}/{uuid4().hex}{extension}"


class SalonSettings(models.Model):
    opening_time = models.TimeField()
    closing_time = models.TimeField()
    working_days = models.JSONField(default=list)
    booking_advance_days = models.PositiveIntegerField(default=60)
    cancellation_policy = models.TextField(blank=True)
    break_start = models.TimeField(null=True, blank=True)
    break_end = models.TimeField(null=True, blank=True)
    salon_name = models.CharField(max_length=255, default="Luxe Hair Studio")
    salon_phone = models.CharField(max_length=30, blank=True)
    salon_email = models.EmailField(blank=True)
    updated_at = models.DateTimeField(auto_now=True)


class Appointment(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        CONFIRMED = "confirmed", "Confirmed"
        COMPLETED = "completed", "Completed"
        CANCELLED = "cancelled", "Cancelled"

    class CancellationReason(models.TextChoices):
        SCHEDULE_CHANGE = "schedule_change", "My schedule changed"
        PERSONAL = "personal", "Personal or family matter"
        WRONG_TIME = "wrong_time", "I selected the wrong date or time"
        SERVICE_CHANGE = "service_change", "I want a different service"
        NO_LONGER_NEEDED = "no_longer_needed", "I no longer need the appointment"
        OTHER = "other", "Other"

    customer = models.ForeignKey(
        settings.AUTH_USER_MODEL, related_name="appointments", on_delete=models.PROTECT
    )
    hairstyle = models.ForeignKey(Hairstyle, on_delete=models.PROTECT)
    stylist = models.ForeignKey(Stylist, on_delete=models.PROTECT)
    appointment_date = models.DateField(db_index=True)
    start_time = models.TimeField()
    end_time = models.TimeField()
    total_price = models.DecimalField(max_digits=10, decimal_places=2)
    deposit_amount = models.PositiveIntegerField()
    booking_status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True
    )
    deposit_hold_expires_at = models.DateTimeField(null=True, blank=True)
    balance_paid_amount = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True
    )
    balance_paid_at = models.DateTimeField(null=True, blank=True)
    balance_paid_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        related_name="recorded_balance_payments",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
    )
    cancellation_reason = models.CharField(
        max_length=30, choices=CancellationReason.choices, blank=True
    )
    customer_archived_at = models.DateTimeField(null=True, blank=True)
    customer_notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-appointment_date", "-start_time"]
        constraints = [
            models.CheckConstraint(
                condition=~Q(booking_status="cancelled") | Q(end_time__gte=models.F("start_time")),
                name="valid_cancelled_booking_times",
            )
        ]
        indexes = [
            models.Index(fields=["stylist", "appointment_date", "start_time"]),
        ]

    def clean(self):
        if self.end_time <= self.start_time:
            raise ValidationError("End time must be after start time.")

    def remaining_balance(self, deposit_paid_amount=None):
        deposit_amount = (
            Decimal(self.deposit_amount)
            if deposit_paid_amount is None
            else Decimal(deposit_paid_amount)
        )
        recorded_balance = self.balance_paid_amount or Decimal("0.00")
        return max(
            Decimal(self.total_price) - deposit_amount - recorded_balance,
            Decimal("0.00"),
        )

    def __str__(self):
        return f"{self.customer.full_name} - {self.appointment_date} {self.start_time}"


class RefundRequest(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending admin review"
        APPROVED = "approved", "Approved"
        DECLINED = "declined", "Declined"
        REFUNDED = "refunded", "Refunded"

    appointment = models.OneToOneField(
        Appointment, related_name="refund_request", on_delete=models.PROTECT
    )
    amount_requested = models.PositiveIntegerField()
    amount_refunded = models.PositiveIntegerField(default=0)
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True
    )
    refund_reference = models.CharField(max_length=40, blank=True)
    admin_note = models.TextField(blank=True)
    requested_at = models.DateTimeField(auto_now_add=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    processed_at = models.DateTimeField(null=True, blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="reviewed_refund_requests",
    )
    processed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="processed_refund_requests",
    )

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(amount_refunded__lte=models.F("amount_requested")),
                name="refund_amount_not_over_requested",
            )
        ]

    def __str__(self):
        return f"Refund request for appointment {self.appointment_id} ({self.status})"


class MpesaPayment(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        PAID = "paid", "Paid"
        FAILED = "failed", "Failed"
        REVIEW = "review", "Needs review"

    appointment = models.ForeignKey(
        Appointment, related_name="mpesa_payments", on_delete=models.PROTECT
    )
    phone_number = models.CharField(max_length=16)
    amount = models.PositiveIntegerField()
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True
    )
    merchant_request_id = models.CharField(max_length=100, blank=True)
    checkout_request_id = models.CharField(
        max_length=100, blank=True, null=True, unique=True
    )
    receipt_number = models.CharField(max_length=40, blank=True)
    result_code = models.CharField(max_length=20, blank=True)
    result_description = models.TextField(blank=True)
    expires_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Deposit for appointment {self.appointment_id} ({self.status})"


class DepositProof(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending review"
        VERIFIED = "verified", "Verified"
        REJECTED = "rejected", "Rejected"

    appointment = models.ForeignKey(
        Appointment, related_name="deposit_proofs", on_delete=models.PROTECT
    )
    amount_paid = models.PositiveIntegerField()
    transaction_code = models.CharField(max_length=32, blank=True)
    screenshot = models.ImageField(
        storage=private_proof_storage,
        upload_to=deposit_proof_upload_path,
        blank=True,
    )
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True
    )
    submitted_at = models.DateTimeField(auto_now_add=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="reviewed_deposit_proofs",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    review_note = models.TextField(blank=True)

    class Meta:
        ordering = ["-submitted_at"]
        constraints = [
            models.UniqueConstraint(
                Lower("transaction_code"),
                condition=~Q(transaction_code=""),
                name="unique_nonempty_deposit_transaction_code",
            )
        ]

    def __str__(self):
        return f"Deposit proof for appointment {self.appointment_id} ({self.status})"

# Create your models here.
