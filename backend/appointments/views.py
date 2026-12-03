from datetime import datetime, timedelta
from decimal import Decimal
import mimetypes
import re

from django.db import IntegrityError, transaction
from django.db.models import Prefetch
from django.http import FileResponse
from django.utils import timezone
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from accounts.models import User
from accounts.permissions import IsAdmin
from hairstyles.models import Hairstyle
from stylists.models import Stylist
from .models import Appointment, DepositProof, MpesaPayment, RefundRequest, SalonSettings
from .mpesa import initiate_mpesa_payment
from .notifications import send_confirmation_email
from .scheduling import slot_blocking_appointments
from .serializers import AppointmentSerializer, DepositProofSubmissionSerializer


class AppointmentViewSet(viewsets.ModelViewSet):
    serializer_class = AppointmentSerializer
    permission_classes = [IsAuthenticated]

    def create(self, request, *args, **kwargs):
        response = super().create(request, *args, **kwargs)
        if hasattr(self, "mpesa_payment_result"):
            response.data["mpesa_payment"] = self.mpesa_payment_result
        return response

    def perform_create(self, serializer):
        phone_number = serializer.validated_data["payment_phone_number"]
        appointment = serializer.save()
        self.mpesa_payment_result = initiate_mpesa_payment(appointment, phone_number)

    def update(self, request, *args, **kwargs):
        if getattr(request.user, "role", None) == User.Role.CUSTOMER:
            if not kwargs.get("partial", False):
                return Response(
                    {"detail": "Customers can only make partial appointment edits."},
                    status=status.HTTP_405_METHOD_NOT_ALLOWED,
                )
            appointment = self.get_object()
            with transaction.atomic():
                appointment = Appointment.objects.select_for_update().get(
                    pk=appointment.pk
                )
                Stylist.objects.select_for_update().get(pk=appointment.stylist_id)
                list(
                    MpesaPayment.objects.select_for_update().filter(
                        appointment=appointment
                    )
                )
                list(
                    DepositProof.objects.select_for_update().filter(
                        appointment=appointment
                    )
                )
                serializer = self.get_serializer(
                    appointment, data=request.data, partial=True
                )
                serializer.is_valid(raise_exception=True)
                self.perform_update(serializer)
                updated_appointment = self._refreshed_appointment(serializer.instance)
                return Response(self.get_serializer(updated_appointment).data)

        response = super().update(request, *args, **kwargs)
        if hasattr(self, "email_notification_result"):
            response.data["email_notification"] = self.email_notification_result
        return response

    def destroy(self, request, *args, **kwargs):
        return Response(
            {"detail": "Appointment records cannot be permanently deleted."},
            status=status.HTTP_405_METHOD_NOT_ALLOWED,
        )

    def perform_update(self, serializer):
        previous_status = serializer.instance.booking_status
        was_confirmed = previous_status == Appointment.Status.CONFIRMED
        with transaction.atomic():
            appointment = serializer.save()
            if (
                previous_status != Appointment.Status.CANCELLED
                and appointment.booking_status == Appointment.Status.CANCELLED
            ):
                self._create_refund_request(appointment)
        if (
            getattr(self.request.user, "role", None) == User.Role.ADMIN
            and not was_confirmed
            and appointment.booking_status == Appointment.Status.CONFIRMED
        ):
            self.email_notification_result = send_confirmation_email(appointment)

    def _create_refund_request(self, appointment):
        payments = appointment.mpesa_payments.order_by("-created_at")
        payment = None
        for payment_status in (
            MpesaPayment.Status.PAID,
            MpesaPayment.Status.REVIEW,
            MpesaPayment.Status.PENDING,
        ):
            payment = payments.filter(status=payment_status).first()
            if payment:
                break
        if payment:
            amount_requested = payment.amount
        else:
            proof = appointment.deposit_proofs.filter(
                status__in={DepositProof.Status.PENDING, DepositProof.Status.VERIFIED}
            ).order_by("-submitted_at").first()
            if not proof:
                return None
            amount_requested = proof.amount_paid
        refund_request, _created = RefundRequest.objects.get_or_create(
            appointment=appointment,
            defaults={"amount_requested": amount_requested},
        )
        return refund_request

    def _refreshed_appointment(self, appointment):
        return Appointment.objects.select_related(
            "customer", "hairstyle", "stylist", "balance_paid_by",
            "refund_request", "refund_request__reviewed_by",
            "refund_request__processed_by",
        ).prefetch_related(
            Prefetch(
                "mpesa_payments",
                queryset=MpesaPayment.objects.order_by("-created_at"),
                to_attr="prefetched_mpesa_payments",
            ),
            Prefetch(
                "deposit_proofs",
                queryset=DepositProof.objects.select_related("reviewed_by").order_by(
                    "-submitted_at"
                ),
                to_attr="prefetched_deposit_proofs",
            ),
        ).get(pk=appointment.pk)

    @action(detail=True, methods=["post"], url_path="initiate-mpesa-payment")
    def initiate_mpesa_payment(self, request, pk=None):
        appointment = self.get_object()
        if (
            getattr(request.user, "role", None) != User.Role.CUSTOMER
            or appointment.customer_id != request.user.id
        ):
            return Response({"detail": "Only the appointment's customer can pay this deposit."}, status=403)
        if appointment.booking_status != Appointment.Status.PENDING:
            return Response({"detail": "Only pending appointments can accept a deposit."}, status=400)
        phone_number = request.data.get("phone_number")
        if not isinstance(phone_number, str) or not phone_number.strip():
            return Response({"phone_number": "Enter a phone number for the M-Pesa prompt."}, status=400)
        return Response({
            "mpesa_payment": initiate_mpesa_payment(appointment, phone_number)
        })

    @action(
        detail=True,
        methods=["post"],
        url_path="submit-deposit-proof",
        parser_classes=[MultiPartParser, FormParser],
    )
    def submit_deposit_proof(self, request, pk=None):
        appointment = self.get_object()
        if (
            getattr(request.user, "role", None) != User.Role.CUSTOMER
            or appointment.customer_id != request.user.id
        ):
            return Response(
                {"detail": "Only the appointment's customer can submit payment proof."},
                status=status.HTTP_403_FORBIDDEN,
            )
        if appointment.booking_status != Appointment.Status.PENDING:
            return Response(
                {"detail": "Payment proof can only be submitted for a pending appointment."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if appointment.mpesa_payments.filter(status=MpesaPayment.Status.PAID).exists():
            return Response(
                {"detail": "This deposit has already been verified as paid."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        latest_proof = appointment.deposit_proofs.first()
        if latest_proof and latest_proof.status == DepositProof.Status.PENDING:
            return Response(
                {"detail": "Your payment proof is awaiting admin review."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        proof_serializer = DepositProofSubmissionSerializer(data=request.data)
        proof_serializer.is_valid(raise_exception=True)
        if proof_serializer.validated_data["amount_paid"] > appointment.total_price:
            return Response(
                {"amount_paid": "The paid amount cannot exceed the service price."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            with transaction.atomic():
                locked_appointment = Appointment.objects.select_for_update().get(
                    pk=appointment.pk
                )
                if locked_appointment.booking_status != Appointment.Status.PENDING:
                    return Response(
                        {"detail": "Payment proof can only be submitted for a pending appointment."},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                if locked_appointment.mpesa_payments.filter(
                    status=MpesaPayment.Status.PAID
                ).exists():
                    return Response(
                        {"detail": "This deposit has already been verified as paid."},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                if locked_appointment.deposit_proofs.filter(
                    status=DepositProof.Status.PENDING
                ).exists():
                    return Response(
                        {"detail": "Your payment proof is awaiting admin review."},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                DepositProof.objects.create(
                    appointment=locked_appointment,
                    **proof_serializer.validated_data,
                )
        except IntegrityError:
            return Response(
                {"transaction_code": "This transaction code has already been submitted."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        appointment = self._refreshed_appointment(appointment)
        return Response(
            AppointmentSerializer(appointment, context={"request": request}).data,
            status=status.HTTP_201_CREATED,
        )

    @action(
        detail=True,
        methods=["get"],
        url_path="deposit-proof-image",
    )
    def deposit_proof_image(self, request, pk=None):
        appointment = self.get_object()
        proof = appointment.deposit_proofs.first()
        if not proof or not proof.screenshot:
            return Response(
                {"detail": "No payment screenshot was submitted."},
                status=status.HTTP_404_NOT_FOUND,
            )
        content_type = mimetypes.guess_type(proof.screenshot.name)[0] or "application/octet-stream"
        response = FileResponse(
            proof.screenshot.open("rb"),
            content_type=content_type,
        )
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        response["Content-Security-Policy"] = "default-src 'none'; sandbox"
        return response

    @action(
        detail=True,
        methods=["post"],
        url_path="verify-deposit-proof",
        permission_classes=[IsAdmin],
    )
    def verify_deposit_proof(self, request, pk=None):
        appointment = self.get_object()
        with transaction.atomic():
            appointment = Appointment.objects.select_for_update().get(pk=appointment.pk)
            proof = DepositProof.objects.select_for_update().filter(
                appointment=appointment
            ).first()
            if not proof:
                return Response(
                    {"detail": "No customer payment proof was submitted."},
                    status=status.HTTP_404_NOT_FOUND,
                )
            if proof.status == DepositProof.Status.VERIFIED:
                return Response(AppointmentSerializer(appointment, context={"request": request}).data)
            if proof.status != DepositProof.Status.PENDING:
                return Response(
                    {"detail": "Only pending payment proof can be verified."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if appointment.booking_status != Appointment.Status.PENDING:
                return Response(
                    {"detail": "Only pending appointments can have a deposit verified."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if proof.amount_paid > appointment.total_price:
                return Response(
                    {"detail": "The reported payment exceeds the booking price and cannot be verified."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            locked_payments = list(
                appointment.mpesa_payments.select_for_update().all()
            )
            paid_payment = next(
                (
                    payment
                    for payment in locked_payments
                    if payment.status == MpesaPayment.Status.PAID
                ),
                None,
            )
            if paid_payment:
                proof.review_note = "M-Pesa independently confirmed this deposit."
            else:
                if proof.transaction_code and MpesaPayment.objects.filter(
                    status=MpesaPayment.Status.PAID,
                    receipt_number__iexact=proof.transaction_code,
                ).exclude(appointment=appointment).exists():
                    return Response(
                        {"detail": "This M-Pesa transaction code is already recorded for another booking."},
                        status=status.HTTP_409_CONFLICT,
                    )
                pending_payment = next(
                    (
                        payment for payment in locked_payments
                        if payment.status in {
                            MpesaPayment.Status.PENDING,
                            MpesaPayment.Status.REVIEW,
                        }
                        and payment.amount == proof.amount_paid
                    ),
                    None,
                )
                if pending_payment:
                    pending_payment.status = MpesaPayment.Status.PAID
                    pending_payment.amount = proof.amount_paid
                    pending_payment.receipt_number = (
                        proof.transaction_code or pending_payment.receipt_number
                    )
                    pending_payment.result_description = (
                        "Manually verified by an admin from customer-submitted proof."
                    )
                    pending_payment.save(
                        update_fields=[
                            "status", "amount", "receipt_number", "result_description",
                            "updated_at"
                        ]
                    )
                else:
                    latest_payment = appointment.mpesa_payments.first()
                    MpesaPayment.objects.create(
                        appointment=appointment,
                        phone_number=latest_payment.phone_number if latest_payment else "",
                        amount=proof.amount_paid,
                        status=MpesaPayment.Status.PAID,
                        receipt_number=proof.transaction_code,
                        result_description="Manually verified by an admin from customer-submitted proof.",
                        expires_at=timezone.now(),
                    )
                proof.review_note = "Verified by an admin after checking the M-Pesa transaction."
            proof.status = DepositProof.Status.VERIFIED
            proof.reviewed_by = request.user
            proof.reviewed_at = timezone.now()
            proof.save(
                update_fields=["status", "reviewed_by", "reviewed_at", "review_note"]
            )

        appointment = self._refreshed_appointment(appointment)
        return Response(AppointmentSerializer(appointment, context={"request": request}).data)

    @action(
        detail=True,
        methods=["post"],
        url_path="reject-deposit-proof",
        permission_classes=[IsAdmin],
    )
    def reject_deposit_proof(self, request, pk=None):
        appointment = self.get_object()
        note = request.data.get("note")
        if not isinstance(note, str) or not note.strip():
            return Response(
                {"note": "Provide a reason so the customer knows what to correct."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if len(note.strip()) > 500:
            return Response(
                {"note": "The review note must be 500 characters or fewer."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        with transaction.atomic():
            appointment = Appointment.objects.select_for_update().get(pk=appointment.pk)
            proof = DepositProof.objects.select_for_update().filter(
                appointment=appointment
            ).first()
            if not proof or proof.status != DepositProof.Status.PENDING:
                return Response(
                    {"detail": "No pending payment proof is available to reject."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if appointment.mpesa_payments.filter(status=MpesaPayment.Status.PAID).exists():
                return Response(
                    {"detail": "The deposit is already verified as paid."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            proof.status = DepositProof.Status.REJECTED
            proof.reviewed_by = request.user
            proof.reviewed_at = timezone.now()
            proof.review_note = note.strip()
            proof.save(
                update_fields=["status", "reviewed_by", "reviewed_at", "review_note"]
            )
        appointment = self._refreshed_appointment(appointment)
        return Response(AppointmentSerializer(appointment, context={"request": request}).data)

    @action(
        detail=True,
        methods=["post"],
        url_path="resend-confirmation-email",
        permission_classes=[IsAdmin],
    )
    def resend_confirmation_email(self, request, pk=None):
        appointment = self.get_object()
        if appointment.booking_status != Appointment.Status.CONFIRMED:
            return Response(
                {"detail": "Only confirmed appointments can receive a confirmation email."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response({"email_notification": send_confirmation_email(appointment)})

    @action(
        detail=True,
        methods=["post"],
        url_path="record-balance-payment",
        permission_classes=[IsAdmin],
    )
    def record_balance_payment(self, request, pk=None):
        appointment = self.get_object()
        with transaction.atomic():
            appointment = Appointment.objects.select_for_update().get(pk=appointment.pk)
            if appointment.booking_status != Appointment.Status.CONFIRMED:
                return Response(
                    {"detail": "Only confirmed appointments can record a balance payment."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            paid_deposit = appointment.mpesa_payments.select_for_update().filter(
                status=MpesaPayment.Status.PAID
            ).order_by("-created_at").first()
            if not paid_deposit:
                return Response(
                    {"detail": "The deposit must be verified before recording the balance."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if appointment.balance_paid_at:
                appointment = self._refreshed_appointment(appointment)
                return Response(AppointmentSerializer(
                    appointment, context={"request": request}
                ).data)

            balance_due = appointment.remaining_balance(paid_deposit.amount)
            if balance_due <= Decimal("0.00"):
                return Response(
                    {"detail": "No remaining balance is due for this appointment."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            appointment.balance_paid_amount = (
                appointment.balance_paid_amount or Decimal("0.00")
            ) + balance_due
            appointment.balance_paid_at = timezone.now()
            appointment.balance_paid_by = request.user
            appointment.save(
                update_fields=[
                    "balance_paid_amount",
                    "balance_paid_at",
                    "balance_paid_by",
                    "updated_at",
                ]
            )

        appointment = self._refreshed_appointment(appointment)
        return Response(AppointmentSerializer(
            appointment, context={"request": request}
        ).data)

    def get_queryset(self):
        user = self.request.user
        queryset = Appointment.objects.select_related(
            "customer", "hairstyle", "stylist", "balance_paid_by",
            "refund_request", "refund_request__reviewed_by",
            "refund_request__processed_by",
        ).prefetch_related(
            Prefetch(
                "mpesa_payments",
                queryset=MpesaPayment.objects.order_by("-created_at"),
                to_attr="prefetched_mpesa_payments",
            ),
            Prefetch(
                "deposit_proofs",
                queryset=DepositProof.objects.select_related("reviewed_by").order_by(
                    "-submitted_at"
                ),
                to_attr="prefetched_deposit_proofs",
            ),
        )
        queryset = (
            queryset.all()
            if getattr(user, "role", None) == User.Role.ADMIN
            else queryset.filter(customer=user, customer_archived_at__isnull=True)
        )
        if search := self.request.query_params.get("search"):
            queryset = queryset.filter(customer__full_name__icontains=search)
        if date := self.request.query_params.get("date"):
            queryset = queryset.filter(appointment_date=date)
        if booking_status := self.request.query_params.get("status"):
            queryset = queryset.filter(booking_status=booking_status)
        if hairstyle := self.request.query_params.get("hairstyle"):
            queryset = queryset.filter(hairstyle_id=hairstyle)
        return queryset

    @action(detail=True, methods=["patch"], url_path="cancel")
    def cancel(self, request, pk=None):
        appointment = self.get_object()
        reason = request.data.get("cancellation_reason")
        allowed_reasons = {value for value, _label in Appointment.CancellationReason.choices}
        if reason not in allowed_reasons:
            return Response(
                {"cancellation_reason": "Select a valid cancellation reason."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        with transaction.atomic():
            appointment = Appointment.objects.select_for_update().get(pk=appointment.pk)
            if appointment.booking_status not in {
                Appointment.Status.PENDING,
                Appointment.Status.CONFIRMED,
            }:
                return Response(
                    {"detail": "Only pending or confirmed appointments can be cancelled."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            appointment.booking_status = Appointment.Status.CANCELLED
            appointment.cancellation_reason = reason
            appointment.save(
                update_fields=["booking_status", "cancellation_reason", "updated_at"]
            )
            self._create_refund_request(appointment)
            appointment = self._refreshed_appointment(appointment)
        return Response(AppointmentSerializer(appointment, context={"request": request}).data)

    @action(
        detail=True,
        methods=["post"],
        url_path="review-refund",
        permission_classes=[IsAdmin],
    )
    def review_refund(self, request, pk=None):
        decision = request.data.get("action")
        if not isinstance(decision, str) or decision not in {
            "approve",
            "decline",
            "record_refund",
        }:
            return Response(
                {"action": "Choose approve, decline, or record_refund."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        admin_note = request.data.get("admin_note", "")
        if not isinstance(admin_note, str) or len(admin_note) > 1000:
            return Response(
                {"admin_note": "Enter a note of 1000 characters or fewer."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if decision == "decline" and not admin_note.strip():
            return Response(
                {"admin_note": "Enter a reason for declining the refund request."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        with transaction.atomic():
            appointment = Appointment.objects.select_for_update().get(pk=pk)
            if appointment.booking_status != Appointment.Status.CANCELLED:
                return Response(
                    {"detail": "Refund requests can only be reviewed for cancelled appointments."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            refund_request = RefundRequest.objects.select_for_update().filter(
                appointment=appointment
            ).first()
            if not refund_request:
                return Response(
                    {"detail": "No deposit refund request exists for this appointment."},
                    status=status.HTTP_404_NOT_FOUND,
                )

            now = timezone.now()
            if decision in {"approve", "decline"}:
                if refund_request.status != RefundRequest.Status.PENDING:
                    return Response(
                        {"detail": "Only pending refund requests can be approved or declined."},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                refund_request.status = (
                    RefundRequest.Status.APPROVED
                    if decision == "approve"
                    else RefundRequest.Status.DECLINED
                )
                refund_request.admin_note = admin_note.strip()
                refund_request.reviewed_by = request.user
                refund_request.reviewed_at = now
                refund_request.save(
                    update_fields=[
                        "status", "admin_note", "reviewed_by", "reviewed_at"
                    ]
                )
            else:
                if refund_request.status != RefundRequest.Status.APPROVED:
                    return Response(
                        {"detail": "Approve the refund request before recording a refund."},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                raw_amount = request.data.get("amount_refunded")
                if isinstance(raw_amount, bool):
                    return Response(
                        {"amount_refunded": "Enter a valid whole-shilling amount."},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                try:
                    amount_refunded = int(raw_amount)
                except (TypeError, ValueError):
                    return Response(
                        {"amount_refunded": "Enter a valid whole-shilling amount."},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                raw_reference = request.data.get("refund_reference", "")
                if not isinstance(raw_reference, str):
                    return Response(
                        {"refund_reference": "Enter a valid M-Pesa refund reference."},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                refund_reference = raw_reference.strip().upper()
                if amount_refunded < 1 or amount_refunded > refund_request.amount_requested:
                    return Response(
                        {
                            "amount_refunded": (
                                "Enter an amount between 1 and the requested refund."
                            )
                        },
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                if not re.fullmatch(r"[A-Z0-9]{5,40}", refund_reference):
                    return Response(
                        {
                            "refund_reference": (
                                "Enter a valid M-Pesa refund reference using 5–40 letters or numbers."
                            )
                        },
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                refund_request.status = RefundRequest.Status.REFUNDED
                refund_request.amount_refunded = amount_refunded
                refund_request.refund_reference = refund_reference
                refund_request.processed_by = request.user
                refund_request.processed_at = now
                if admin_note.strip():
                    refund_request.admin_note = admin_note.strip()
                refund_request.save(
                    update_fields=[
                        "status",
                        "amount_refunded",
                        "refund_reference",
                        "processed_by",
                        "processed_at",
                        "admin_note",
                    ]
                )

            appointment = self._refreshed_appointment(appointment)
        return Response(AppointmentSerializer(appointment, context={"request": request}).data)

    @action(detail=True, methods=["delete"], url_path="archive")
    def archive(self, request, pk=None):
        appointment = self.get_object()
        if (
            getattr(request.user, "role", None) != User.Role.CUSTOMER
            or appointment.customer_id != request.user.id
        ):
            return Response(
                {"detail": "Only the appointment's customer can remove it from their list."},
                status=status.HTTP_403_FORBIDDEN,
            )
        if appointment.booking_status != Appointment.Status.CANCELLED:
            return Response(
                {"detail": "Only cancelled appointments can be removed from your list."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        with transaction.atomic():
            appointment = Appointment.objects.select_for_update().get(pk=appointment.pk)
            if appointment.booking_status != Appointment.Status.CANCELLED:
                return Response(
                    {"detail": "Only cancelled appointments can be removed from your list."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            refund_request = RefundRequest.objects.select_for_update().filter(
                appointment=appointment
            ).first()
            if refund_request and refund_request.status in {
                RefundRequest.Status.PENDING,
                RefundRequest.Status.APPROVED,
            }:
                return Response(
                    {"detail": "Keep this appointment visible until the refund request is resolved."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            appointment.customer_archived_at = timezone.now()
            appointment.save(update_fields=["customer_archived_at", "updated_at"])
        return Response(status=status.HTTP_204_NO_CONTENT)


class AvailabilityViewSet(viewsets.ViewSet):
    permission_classes = [IsAuthenticated]

    def list(self, request):
        date_value = request.query_params.get("date")
        stylist_id = request.query_params.get("stylist_id")
        hairstyle_id = request.query_params.get("hairstyle_id")
        appointment_id = request.query_params.get("appointment_id")
        if not all([date_value, stylist_id, hairstyle_id]):
            return Response({"detail": "date, stylist_id, and hairstyle_id are required."}, status=400)
        try:
            appointment_date = datetime.strptime(date_value, "%Y-%m-%d").date()
            stylist = Stylist.objects.get(pk=stylist_id, is_active=True)
            hairstyle = Hairstyle.objects.get(pk=hairstyle_id, is_available=True)
        except (ValueError, Stylist.DoesNotExist, Hairstyle.DoesNotExist):
            return Response({"detail": "Invalid date or service selection."}, status=400)

        editable_appointment = None
        if appointment_id:
            if getattr(request.user, "role", None) != User.Role.CUSTOMER:
                return Response({"detail": "Only customers can check edit availability."}, status=403)
            try:
                editable_appointment = Appointment.objects.get(
                    pk=appointment_id,
                    customer=request.user,
                    customer_archived_at__isnull=True,
                )
            except (Appointment.DoesNotExist, ValueError):
                return Response({"detail": "Invalid appointment selection."}, status=400)
            if editable_appointment.booking_status not in {
                Appointment.Status.PENDING,
                Appointment.Status.CONFIRMED,
            }:
                return Response(
                    {"detail": "Only pending or confirmed appointments can be edited."},
                    status=400,
                )

        settings = SalonSettings.objects.first()
        opening = settings.opening_time if settings else datetime.strptime("09:00", "%H:%M").time()
        closing = settings.closing_time if settings else datetime.strptime("18:00", "%H:%M").time()
        now = datetime.now()
        if appointment_date < now.date():
            return Response({"date": date_value, "slots": []})
        if settings and appointment_date > now.date() + timedelta(days=settings.booking_advance_days):
            return Response({"date": date_value, "slots": []})

        django_working_day = (appointment_date.weekday() + 1) % 7
        schedule = stylist.schedules.filter(working_day=django_working_day, is_available=True).first()
        if schedule:
            opening = max(opening, schedule.start_time)
            closing = min(closing, schedule.end_time)

        booked = slot_blocking_appointments(stylist, appointment_date)
        if editable_appointment:
            booked = booked.exclude(pk=editable_appointment.pk)
        slots = []
        cursor = datetime.combine(appointment_date, opening)
        close = datetime.combine(appointment_date, closing)
        while cursor + timedelta(minutes=hairstyle.duration_minutes) <= close:
            end = cursor + timedelta(minutes=hairstyle.duration_minutes)
            if cursor <= now:
                cursor += timedelta(minutes=30)
                continue
            overlap = any(cursor.time() < item.end_time and end.time() > item.start_time for item in booked)
            if not overlap:
                slots.append(cursor.time().strftime("%H:%M"))
            cursor += timedelta(minutes=30)
        return Response({"date": date_value, "slots": slots})

# Create your views here.
