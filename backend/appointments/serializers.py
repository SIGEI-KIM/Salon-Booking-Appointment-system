from datetime import datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
import re
import warnings

from PIL import Image, UnidentifiedImageError
from django.db import transaction
from django.utils import timezone
from rest_framework import serializers

from accounts.models import User
from .models import Appointment, DepositProof, MpesaPayment, RefundRequest, SalonSettings
from .mpesa import normalize_mpesa_phone
from .scheduling import (
    appointment_start_datetime,
    deposit_hold_deadline,
    slot_blocking_appointments,
)
from stylists.models import Stylist


MAX_DEPOSIT_PROOF_IMAGE_SIZE = 5 * 1024 * 1024


class DepositScreenshotField(serializers.ImageField):
    def to_internal_value(self, data):
        if getattr(data, "size", 0) > MAX_DEPOSIT_PROOF_IMAGE_SIZE:
            raise serializers.ValidationError("The screenshot must be 5 MB or smaller.")
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("error", Image.DecompressionBombWarning)
                return super().to_internal_value(data)
        except (
            Image.DecompressionBombError,
            Image.DecompressionBombWarning,
            OSError,
            UnidentifiedImageError,
        ) as error:
            raise serializers.ValidationError("Upload a valid image file.") from error


class AppointmentSerializer(serializers.ModelSerializer):
    customer_name = serializers.CharField(source="customer.full_name", read_only=True)
    hairstyle_name = serializers.CharField(source="hairstyle.hairstyle_name", read_only=True)
    stylist_name = serializers.CharField(source="stylist.full_name", read_only=True)
    payment_phone_number = serializers.CharField(write_only=True, required=False, max_length=30)
    requested_deposit_amount = serializers.IntegerField(
        write_only=True, required=True, min_value=1
    )
    deposit_status = serializers.SerializerMethodField()
    deposit_expires_at = serializers.SerializerMethodField()
    deposit_phone_number = serializers.SerializerMethodField()
    deposit_receipt_number = serializers.SerializerMethodField()
    deposit_status_detail = serializers.SerializerMethodField()
    deposit_updated_at = serializers.SerializerMethodField()
    deposit_paid_amount = serializers.SerializerMethodField()
    deposit_paid_at = serializers.SerializerMethodField()
    deposit_paid_at_label = serializers.SerializerMethodField()
    deposit_proof = serializers.SerializerMethodField()
    balance_due_amount = serializers.SerializerMethodField()
    balance_paid_amount = serializers.DecimalField(
        max_digits=10, decimal_places=2, read_only=True, allow_null=True
    )
    balance_paid_at = serializers.DateTimeField(read_only=True, allow_null=True)
    balance_paid_by_name = serializers.SerializerMethodField()
    is_fully_paid = serializers.SerializerMethodField()
    can_edit = serializers.SerializerMethodField()
    refund_request = serializers.SerializerMethodField()

    class Meta:
        model = Appointment
        fields = [
            "id", "customer", "customer_name", "hairstyle", "hairstyle_name",
            "stylist", "stylist_name", "appointment_date", "start_time", "end_time",
            "total_price", "deposit_amount", "requested_deposit_amount",
            "deposit_status", "deposit_expires_at",
            "deposit_phone_number", "deposit_receipt_number", "deposit_status_detail",
            "deposit_updated_at", "deposit_paid_amount", "deposit_paid_at",
            "deposit_paid_at_label",
            "balance_due_amount", "balance_paid_amount", "balance_paid_at",
            "balance_paid_by_name", "is_fully_paid", "can_edit", "refund_request",
            "deposit_proof",
            "payment_phone_number", "booking_status", "cancellation_reason", "customer_notes",
            "created_at", "updated_at",
        ]
        read_only_fields = [
            "customer", "end_time", "total_price", "deposit_amount", "cancellation_reason",
            "balance_paid_amount", "balance_paid_at", "created_at", "updated_at",
            "can_edit",
        ]

    def _payment_attempts(self, appointment):
        attempts = getattr(appointment, "prefetched_mpesa_payments", None)
        return attempts if attempts is not None else list(appointment.mpesa_payments.all())

    def _deposit_payment(self, appointment):
        attempts = self._payment_attempts(appointment)
        return next(
            (attempt for attempt in attempts if attempt.status == MpesaPayment.Status.PAID),
            attempts[0] if attempts else None,
        )

    def _paid_deposit_payment(self, appointment):
        return next(
            (
                attempt
                for attempt in self._payment_attempts(appointment)
                if attempt.status == MpesaPayment.Status.PAID
            ),
            None,
        )

    def _deposit_proofs(self, appointment):
        proofs = getattr(appointment, "prefetched_deposit_proofs", None)
        return proofs if proofs is not None else list(
            appointment.deposit_proofs.select_related("reviewed_by").all()
        )

    def _customer_can_edit(self, appointment):
        if appointment.booking_status not in {
            Appointment.Status.PENDING,
            Appointment.Status.CONFIRMED,
        }:
            return False
        if appointment_start_datetime(appointment) <= timezone.now():
            return False
        now = timezone.now()
        return not any(
            (
                payment.status == MpesaPayment.Status.PENDING
                and payment.expires_at > now
            )
            for payment in self._payment_attempts(appointment)
        )

    def get_deposit_proof(self, appointment):
        proofs = self._deposit_proofs(appointment)
        if not proofs:
            return None
        proof = proofs[0]
        return {
            "status": proof.status,
            "amount_paid": proof.amount_paid,
            "transaction_code": proof.transaction_code,
            "has_screenshot": bool(proof.screenshot),
            "submitted_at": proof.submitted_at,
            "reviewed_at": proof.reviewed_at,
            "reviewed_by": proof.reviewed_by.full_name if proof.reviewed_by else "",
            "review_note": proof.review_note,
        }

    def get_deposit_status(self, appointment):
        attempts = self._payment_attempts(appointment)
        if any(attempt.status == MpesaPayment.Status.PAID for attempt in attempts):
            return MpesaPayment.Status.PAID
        if any(attempt.status == MpesaPayment.Status.REVIEW for attempt in attempts):
            return MpesaPayment.Status.REVIEW
        latest_payment = attempts[0] if attempts else None
        now = timezone.now()
        hold_expired = deposit_hold_deadline(appointment) <= now
        if latest_payment and latest_payment.status == MpesaPayment.Status.FAILED:
            if (
                appointment_start_datetime(appointment) <= now
                or self._has_retry_slot_conflict(appointment)
            ):
                return "expired"
            return MpesaPayment.Status.FAILED
        if hold_expired:
            return "expired"
        return latest_payment.status if latest_payment else "unpaid"

    def _has_retry_slot_conflict(self, appointment):
        return slot_blocking_appointments(
            appointment.stylist, appointment.appointment_date
        ).exclude(pk=appointment.pk).filter(
            start_time__lt=appointment.end_time,
            end_time__gt=appointment.start_time,
        ).exists()


    def get_deposit_phone_number(self, appointment):
        payment = self._deposit_payment(appointment)
        return payment.phone_number if payment else ""

    def get_deposit_receipt_number(self, appointment):
        payment = self._deposit_payment(appointment)
        return payment.receipt_number if payment else ""

    def get_deposit_status_detail(self, appointment):
        payment = self._deposit_payment(appointment)
        attempts = self._payment_attempts(appointment)
        latest_payment = attempts[0] if attempts else None
        if (
            latest_payment
            and latest_payment.status == MpesaPayment.Status.FAILED
        ):
            if appointment_start_datetime(appointment) <= timezone.now():
                return "This appointment time has passed. Choose a new time to book again."
            if self._has_retry_slot_conflict(appointment):
                return (
                    "This appointment time is no longer available. Choose a new time "
                    "before retrying the deposit."
                )
            callback_failure_messages = {
                "1": "Your M-Pesa balance is insufficient. Top up your account and retry the deposit.",
                "2001": "The M-Pesa PIN entered was incorrect. Check your PIN and retry the deposit.",
            }
            if latest_payment.result_code in callback_failure_messages:
                return callback_failure_messages[latest_payment.result_code]
        return payment.result_description if payment else ""

    def get_deposit_updated_at(self, appointment):
        payment = self._deposit_payment(appointment)
        return payment.updated_at if payment else None

    def get_deposit_paid_amount(self, appointment):
        payment = self._paid_deposit_payment(appointment)
        return payment.amount if payment else None

    def get_deposit_paid_at(self, appointment):
        payment = self._paid_deposit_payment(appointment)
        return payment.updated_at if payment else None

    def get_deposit_paid_at_label(self, appointment):
        payment = self._paid_deposit_payment(appointment)
        if payment and payment.result_description.startswith(
            "Manually verified by an admin"
        ):
            return "Admin verified at"
        return "Payment received at"

    def get_balance_due_amount(self, appointment):
        payment = self._paid_deposit_payment(appointment)
        deposit_paid_amount = payment.amount if payment else appointment.deposit_amount
        return appointment.remaining_balance(deposit_paid_amount)

    def get_balance_paid_by_name(self, appointment):
        return appointment.balance_paid_by.full_name if appointment.balance_paid_by else ""

    def get_is_fully_paid(self, appointment):
        payment = self._paid_deposit_payment(appointment)
        return bool(
            payment and appointment.remaining_balance(payment.amount) == Decimal("0.00")
        )

    def get_can_edit(self, appointment):
        request = self.context.get("request")
        return bool(
            request
            and getattr(request.user, "role", None) == User.Role.CUSTOMER
            and self._customer_can_edit(appointment)
        )

    def get_refund_request(self, appointment):
        try:
            refund_request = appointment.refund_request
        except RefundRequest.DoesNotExist:
            return None
        return {
            "status": refund_request.status,
            "amount_requested": refund_request.amount_requested,
            "amount_refunded": refund_request.amount_refunded,
            "refund_reference": refund_request.refund_reference,
            "admin_note": refund_request.admin_note,
            "requested_at": refund_request.requested_at,
            "reviewed_at": refund_request.reviewed_at,
            "processed_at": refund_request.processed_at,
            "reviewed_by_name": (
                refund_request.reviewed_by.full_name if refund_request.reviewed_by else ""
            ),
            "processed_by_name": (
                refund_request.processed_by.full_name
                if refund_request.processed_by
                else ""
            ),
        }

    def get_deposit_expires_at(self, appointment):
        return deposit_hold_deadline(appointment)

    def validate(self, attrs):
        request = self.context["request"]
        if self.instance and getattr(request.user, "role", None) == User.Role.CUSTOMER:
            editable_fields = {
                "hairstyle",
                "appointment_date",
                "start_time",
                "booking_status",
            }
            if not set(attrs).issubset(editable_fields):
                raise serializers.ValidationError(
                    "Customers can only edit the hairstyle, date, and start time."
                )
            if not self._customer_can_edit(self.instance):
                raise serializers.ValidationError(
                    "This appointment can no longer be edited. Wait for any M-Pesa prompt to fail or expire, and ensure no payment proof has been submitted."
                )

        if self.instance is None:
            phone_number = attrs.get("payment_phone_number")
            if not phone_number:
                raise serializers.ValidationError({
                    "payment_phone_number": "Enter a phone number for the M-Pesa prompt."
                })
            try:
                attrs["payment_phone_number"] = f"+{normalize_mpesa_phone(phone_number)}"
            except ValueError as error:
                raise serializers.ValidationError({"payment_phone_number": str(error)}) from error

        if (
            self.instance
            and self.instance.booking_status == Appointment.Status.CANCELLED
            and self.instance.cancellation_reason
            and attrs.get("booking_status", Appointment.Status.CANCELLED)
            != Appointment.Status.CANCELLED
        ):
            raise serializers.ValidationError({
                "booking_status": "A customer-cancelled appointment must remain cancelled."
            })
        status_only_update = self.instance is not None and set(attrs).issubset({"booking_status"})
        appointment_date = attrs.get("appointment_date", getattr(self.instance, "appointment_date", None))
        start_time = attrs.get("start_time", getattr(self.instance, "start_time", None))
        hairstyle = attrs.get("hairstyle", getattr(self.instance, "hairstyle", None))
        stylist = attrs.get("stylist", getattr(self.instance, "stylist", None))

        if not all([appointment_date, start_time, hairstyle, stylist]):
            raise serializers.ValidationError("Hairstyle, stylist, date, and start time are required.")
        if self.instance is None and not hairstyle.is_available:
            raise serializers.ValidationError({
                "hairstyle": "This hairstyle is not currently available for booking."
            })
        if self.instance and getattr(request.user, "role", None) == User.Role.CUSTOMER:
            if hairstyle.pk != self.instance.hairstyle_id and not hairstyle.is_available:
                raise serializers.ValidationError({
                    "hairstyle": "This hairstyle is not currently available for booking."
                })
            maximum_deposit = int(
                hairstyle.price.quantize(Decimal("1"), rounding=ROUND_HALF_UP)
            )
            if maximum_deposit < 1:
                raise serializers.ValidationError({
                    "hairstyle": "This hairstyle cannot accept a deposit."
                })
            if (
                self.instance.deposit_amount > maximum_deposit
                and not any(
                    payment.status
                    in {MpesaPayment.Status.PAID, MpesaPayment.Status.REVIEW}
                    for payment in self._payment_attempts(self.instance)
                )
                and not self._deposit_proofs(self.instance)
            ):
                attrs["deposit_amount"] = maximum_deposit
        if self.instance is None:
            maximum_deposit = int(
                hairstyle.price.quantize(Decimal("1"), rounding=ROUND_HALF_UP)
            )
            requested_deposit = attrs["requested_deposit_amount"]
            if requested_deposit > maximum_deposit:
                raise serializers.ValidationError({
                    "requested_deposit_amount": (
                        f"Deposit cannot exceed the service price of KES {maximum_deposit:,}."
                    )
                })
            attrs["deposit_amount"] = attrs.pop("requested_deposit_amount")

        start_dt = datetime.combine(appointment_date, start_time)
        if not status_only_update and start_dt <= datetime.now():
            raise serializers.ValidationError({"start_time": "Appointments cannot be scheduled in the past."})

        settings = SalonSettings.objects.first()
        if settings:
            if start_dt.date() > datetime.now().date() + timedelta(days=settings.booking_advance_days):
                raise serializers.ValidationError({"appointment_date": "Date exceeds the advance booking period."})
            if settings.opening_time and (start_time < settings.opening_time):
                raise serializers.ValidationError({"start_time": "Outside salon opening hours."})

        end_dt = start_dt + timedelta(minutes=hairstyle.duration_minutes)
        attrs["end_time"] = end_dt.time()
        attrs["total_price"] = hairstyle.price

        overlapping = slot_blocking_appointments(stylist, appointment_date).exclude(
            pk=getattr(self.instance, "pk", None)
        ).filter(
            start_time__lt=end_dt.time(),
            end_time__gt=start_time,
        )
        if overlapping.exists():
            raise serializers.ValidationError({"start_time": "This time overlaps another appointment."})

        if "booking_status" in attrs and getattr(request.user, "role", None) != "admin":
            raise serializers.ValidationError({"booking_status": "Only admins can change booking status."})
        if (
            self.instance
            and attrs.get("booking_status") in {
                Appointment.Status.CONFIRMED,
                Appointment.Status.COMPLETED,
            }
            and not self.instance.mpesa_payments.filter(status=MpesaPayment.Status.PAID).exists()
        ):
            raise serializers.ValidationError({
                "booking_status": "The selected M-Pesa deposit must be paid before confirming or completing an appointment."
            })
        if (
            self.instance
            and attrs.get("booking_status") == Appointment.Status.COMPLETED
        ):
            payment = self._paid_deposit_payment(self.instance)
            if payment:
                total_price = attrs.get("total_price", self.instance.total_price)
                remaining_balance = max(
                    Decimal(total_price)
                    - Decimal(payment.amount)
                    - (self.instance.balance_paid_amount or Decimal("0.00")),
                    Decimal("0.00"),
                )
                if remaining_balance > 0:
                    raise serializers.ValidationError({
                        "booking_status": (
                            "Record the remaining balance as paid before completing "
                            "this appointment."
                        )
                    })
        if (
            self.instance
            and getattr(request.user, "role", None) == User.Role.CUSTOMER
            and self.instance.booking_status == Appointment.Status.CONFIRMED
            and any(
                attrs.get(field, getattr(self.instance, field))
                != getattr(self.instance, field)
                for field in ("hairstyle", "appointment_date", "start_time")
            )
        ):
            attrs["booking_status"] = Appointment.Status.PENDING
        return attrs

    def create(self, validated_data):
        validated_data["customer"] = self.context["request"].user
        validated_data.pop("payment_phone_number")
        with transaction.atomic():
            stylist = Stylist.objects.select_for_update().get(pk=validated_data["stylist"].pk)
            appointment_date = validated_data["appointment_date"]
            start_time = validated_data["start_time"]
            end_time = validated_data["end_time"]
            overlap = slot_blocking_appointments(stylist, appointment_date).filter(
                start_time__lt=end_time,
                end_time__gt=start_time,
            ).exists()
            if overlap:
                raise serializers.ValidationError({"start_time": "This time overlaps another appointment."})
            return super().create(validated_data)


class DepositProofSubmissionSerializer(serializers.Serializer):
    amount_paid = serializers.IntegerField(min_value=1)
    transaction_code = serializers.CharField(
        required=False, allow_blank=True, max_length=32
    )
    screenshot = DepositScreenshotField(required=False)

    def validate_transaction_code(self, value):
        value = value.strip().upper()
        if value and not re.fullmatch(r"[A-Z0-9]{5,32}", value):
            raise serializers.ValidationError(
                "Enter a valid M-Pesa transaction code using 5–32 letters or numbers."
            )
        if value and DepositProof.objects.filter(transaction_code__iexact=value).exists():
            raise serializers.ValidationError(
                "This transaction code has already been submitted."
            )
        return value

    def validate_screenshot(self, value):
        if value.size > MAX_DEPOSIT_PROOF_IMAGE_SIZE:
            raise serializers.ValidationError("The screenshot must be 5 MB or smaller.")
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("error", Image.DecompressionBombWarning)
                with Image.open(value) as image:
                    image_format = image.format
                    width, height = image.size
                    image.verify()
        except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as error:
            raise serializers.ValidationError("Upload a valid image file.") from error
        if image_format not in {"JPEG", "PNG", "WEBP"}:
            raise serializers.ValidationError("Use a JPG, PNG, or WebP screenshot.")
        if width * height > 20_000_000:
            raise serializers.ValidationError("The screenshot dimensions are too large.")
        extension = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp"}[image_format]
        value.name = f"deposit-proof{extension}"
        value.seek(0)
        return value

    def validate(self, attrs):
        if not attrs.get("transaction_code") and not attrs.get("screenshot"):
            raise serializers.ValidationError(
                "Enter a transaction code or attach a screenshot."
            )
        return attrs
