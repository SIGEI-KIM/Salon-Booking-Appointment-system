import base64
import hmac
import json
import logging
import re
from datetime import timedelta
from decimal import Decimal, InvalidOperation
from urllib.parse import unquote, urlparse
from zoneinfo import ZoneInfo

import requests
from django.conf import settings
from django.db import transaction
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from .models import Appointment, MpesaPayment
from .scheduling import (
    appointment_start_datetime,
    deposit_hold_deadline,
    slot_blocking_appointments,
)
from stylists.models import Stylist


logger = logging.getLogger(__name__)
NAIROBI_TZ = ZoneInfo("Africa/Nairobi")


def normalize_mpesa_phone(phone_number):
    country_code = settings.MPESA_COUNTRY_CODE
    if not re.fullmatch(r"\d{1,3}", country_code):
        raise ValueError("Invalid M-Pesa country code configuration.")

    phone_number = str(phone_number).strip()
    if not phone_number or not re.fullmatch(r"[+0-9\s().-]+", phone_number):
        raise ValueError("Enter a valid M-Pesa phone number.")

    compact_number = re.sub(r"[\s().-]", "", phone_number)
    if compact_number.startswith("00"):
        compact_number = compact_number[2:]
    elif compact_number.startswith("+"):
        compact_number = compact_number[1:]
    elif compact_number.startswith("0"):
        compact_number = f"{country_code}{compact_number[1:]}"
    elif not compact_number.startswith(country_code):
        compact_number = f"{country_code}{compact_number}"

    if not re.fullmatch(r"[1-9]\d{7,14}", compact_number):
        raise ValueError("Enter a valid M-Pesa phone number.")
    return compact_number


def _failure(payment, detail, *, log_error=False, status=MpesaPayment.Status.FAILED):
    if payment is not None:
        payment.status = status
        payment.result_description = detail
        payment.save(update_fields=["status", "result_description", "updated_at"])
    if log_error:
        logger.error("M-Pesa payment initiation failed: %s", detail)
    return {"status": status, "detail": detail}


def initiate_mpesa_payment(appointment, phone_number):
    required_settings = {
        "MPESA_CONSUMER_KEY": settings.MPESA_CONSUMER_KEY,
        "MPESA_CONSUMER_SECRET": settings.MPESA_CONSUMER_SECRET,
        "MPESA_SHORTCODE": settings.MPESA_SHORTCODE,
        "MPESA_PASSKEY": settings.MPESA_PASSKEY,
        "MPESA_CALLBACK_URL": settings.MPESA_CALLBACK_URL,
        "MPESA_CALLBACK_TOKEN": settings.MPESA_CALLBACK_TOKEN,
    }
    missing_settings = [
        name for name, value in required_settings.items() if not value
    ]
    if missing_settings:
        detail = (
            "M-Pesa is not configured. Missing backend settings: "
            + ", ".join(missing_settings)
            + "."
        )
        logger.error(
            "M-Pesa payment was not configured (appointment_id=%s, missing_settings=%s).",
            appointment.pk,
            ", ".join(missing_settings),
        )
        return {"status": "not_configured", "detail": detail}
    if settings.MPESA_ENVIRONMENT not in {"sandbox", "live"}:
        return {"status": "not_configured", "detail": "MPESA_ENVIRONMENT must be sandbox or live."}

    callback_parts = urlparse(settings.MPESA_CALLBACK_URL)
    callback_path = unquote(callback_parts.path).rstrip("/")
    expected_callback_path = (
        f"/api/payments/mpesa/callback/{settings.MPESA_CALLBACK_TOKEN}"
    )
    if (
        callback_parts.scheme != "https"
        or not callback_parts.hostname
        or callback_path != expected_callback_path
    ):
        return {
            "status": "not_configured",
            "detail": (
                "MPESA_CALLBACK_URL must be a public HTTPS URL ending in "
                "/api/payments/mpesa/callback/<MPESA_CALLBACK_TOKEN>/."
            ),
        }
    callback_url = callback_parts._replace(
        path=f"{callback_parts.path.rstrip('/')}/"
    ).geturl()

    try:
        recipient = normalize_mpesa_phone(phone_number)
    except ValueError as error:
        return {"status": "failed", "detail": str(error)}

    amount = int(appointment.deposit_amount)
    if amount <= 0:
        return {"status": "failed", "detail": "The calculated M-Pesa deposit must be greater than zero."}

    with transaction.atomic():
        locked_appointment = Appointment.objects.select_for_update().get(pk=appointment.pk)
        now = timezone.now()
        expires_at = deposit_hold_deadline(locked_appointment)
        if locked_appointment.booking_status != Appointment.Status.PENDING:
            return {"status": "not_pending", "detail": "This appointment is no longer pending."}
        if locked_appointment.mpesa_payments.filter(status=MpesaPayment.Status.PAID).exists():
            return {"status": "paid", "detail": "The appointment deposit has already been paid."}
        if locked_appointment.mpesa_payments.filter(status=MpesaPayment.Status.REVIEW).exists():
            return {
                "status": "review",
                "detail": "A previous M-Pesa payment needs admin review before another payment can be requested.",
            }
        latest_payment = locked_appointment.mpesa_payments.order_by("-created_at").first()
        if locked_appointment.mpesa_payments.filter(
            status=MpesaPayment.Status.PENDING,
            expires_at__gt=now,
        ).exists():
            return {
                "status": "pending",
                "detail": "An M-Pesa prompt is already pending. Complete it on your phone or wait for it to expire.",
            }

        if appointment_start_datetime(locked_appointment) <= now:
            return {
                "status": "expired",
                "detail": "The appointment time has passed. Please choose another time.",
            }
        failed_attempt = (
            latest_payment is not None
            and latest_payment.status == MpesaPayment.Status.FAILED
        )
        if now >= expires_at and not failed_attempt:
            return {
                "status": "expired",
                "detail": "The payment window expired. Please choose an appointment time again.",
            }
        if failed_attempt:
            Stylist.objects.select_for_update().get(pk=locked_appointment.stylist_id)
            has_slot_conflict = slot_blocking_appointments(
                locked_appointment.stylist, locked_appointment.appointment_date
            ).exclude(pk=locked_appointment.pk).filter(
                start_time__lt=locked_appointment.end_time,
                end_time__gt=locked_appointment.start_time,
            ).exists()
            if has_slot_conflict:
                return {
                    "status": "slot_unavailable",
                    "detail": (
                        "This appointment time is no longer available. Choose a new "
                        "appointment time before retrying the deposit."
                    ),
                }
            if now >= expires_at:
                expires_at = now + timedelta(
                    minutes=settings.MPESA_PAYMENT_HOLD_MINUTES
                )
                locked_appointment.deposit_hold_expires_at = expires_at
                locked_appointment.save(
                    update_fields=["deposit_hold_expires_at", "updated_at"]
                )

        payment = MpesaPayment.objects.create(
            appointment=locked_appointment,
            phone_number=f"+{recipient}",
            amount=amount,
            expires_at=expires_at,
        )
    api_base = (
        "https://sandbox.safaricom.co.ke"
        if settings.MPESA_ENVIRONMENT == "sandbox"
        else "https://api.safaricom.co.ke"
    )

    try:
        token_response = requests.get(
            f"{api_base}/oauth/v1/generate",
            params={"grant_type": "client_credentials"},
            auth=(settings.MPESA_CONSUMER_KEY, settings.MPESA_CONSUMER_SECRET),
            timeout=(5, 10),
        )
        token_response.raise_for_status()
        token_data = token_response.json()
        access_token = token_data.get("access_token") if isinstance(token_data, dict) else None
        if not isinstance(access_token, str) or not access_token:
            return _failure(payment, "Safaricom did not return an access token.", log_error=True)
    except (requests.RequestException, ValueError):
        logger.exception(
            "Safaricom OAuth request failed (appointment_id=%s).",
            appointment.pk,
        )
        return _failure(
            payment,
            "Safaricom authentication failed. Check the Daraja credentials and backend logs.",
        )

    timestamp = timezone.localtime(timezone.now(), NAIROBI_TZ).strftime("%Y%m%d%H%M%S")
    password = base64.b64encode(
        f"{settings.MPESA_SHORTCODE}{settings.MPESA_PASSKEY}{timestamp}".encode("utf-8")
    ).decode("ascii")
    stk_payload = {
        "BusinessShortCode": settings.MPESA_SHORTCODE,
        "Password": password,
        "Timestamp": timestamp,
        "TransactionType": settings.MPESA_TRANSACTION_TYPE,
        "Amount": payment.amount,
        "PartyA": recipient,
        "PartyB": settings.MPESA_SHORTCODE,
        "PhoneNumber": recipient,
        "CallBackURL": callback_url,
        "AccountReference": f"SALON{appointment.pk}",
        "TransactionDesc": "Salon appointment deposit",
    }
    try:
        stk_response = requests.post(
            f"{api_base}/mpesa/stkpush/v1/processrequest",
            json=stk_payload,
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=(5, 15),
        )
        stk_response.raise_for_status()
        response_data = stk_response.json()
    except (requests.RequestException, ValueError):
        logger.exception(
            "Safaricom STK Push result is uncertain (appointment_id=%s).",
            appointment.pk,
        )
        return _failure(
            payment,
            "Safaricom's response was incomplete. Contact the salon before retrying to avoid duplicate payment.",
            log_error=True,
            status=MpesaPayment.Status.REVIEW,
        )

    if not isinstance(response_data, dict):
        return _failure(
            payment,
            "Safaricom returned an unexpected response. Contact the salon before retrying.",
            log_error=True,
            status=MpesaPayment.Status.REVIEW,
        )

    if str(response_data.get("ResponseCode")) != "0":
        detail = response_data.get("ResponseDescription") or response_data.get("errorMessage")
        return _failure(
            payment,
            str(detail or "Safaricom rejected the STK Push request."),
            log_error=True,
        )

    checkout_request_id = response_data.get("CheckoutRequestID")
    if not checkout_request_id:
        return _failure(
            payment,
            "Safaricom accepted the request without a checkout reference.",
            log_error=True,
        )

    payment.merchant_request_id = str(response_data.get("MerchantRequestID", ""))
    payment.checkout_request_id = str(checkout_request_id)
    payment.result_code = "0"
    payment.result_description = str(response_data.get("ResponseDescription", "Prompt sent"))
    payment.save(
        update_fields=[
            "merchant_request_id",
            "checkout_request_id",
            "result_code",
            "result_description",
            "updated_at",
        ]
    )
    return {
        "status": "pending",
        "detail": f"M-Pesa prompt sent to +{recipient}. Enter your PIN to pay KES {payment.amount}.",
        "deposit_amount": payment.amount,
    }


def _acknowledge_callback(result_code=0, result_description="Accepted", status_code=200):
    return JsonResponse(
        {"ResultCode": result_code, "ResultDesc": result_description},
        status=status_code,
    )


@csrf_exempt
@require_POST
def mpesa_callback(request, token):
    expected_token = settings.MPESA_CALLBACK_TOKEN
    if not expected_token or not hmac.compare_digest(token, expected_token):
        return _acknowledge_callback(1, "Invalid callback token", 403)

    try:
        payload = json.loads(request.body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return _acknowledge_callback(1, "Invalid JSON callback", 400)

    callback = payload.get("Body", {}).get("stkCallback") if isinstance(payload, dict) else None
    checkout_request_id = callback.get("CheckoutRequestID") if isinstance(callback, dict) else None
    if not checkout_request_id:
        return _acknowledge_callback(1, "Missing checkout request ID", 400)

    with transaction.atomic():
        payment = MpesaPayment.objects.select_for_update().filter(
            checkout_request_id=checkout_request_id
        ).first()
        if payment is None:
            logger.warning("M-Pesa callback received for an unknown checkout request.")
            return _acknowledge_callback(1, "Unknown checkout request", 404)
        if payment.status == MpesaPayment.Status.PAID:
            return _acknowledge_callback()

        result_code = str(callback.get("ResultCode", ""))
        payment.result_code = result_code
        payment.result_description = str(callback.get("ResultDesc", ""))
        if result_code != "0":
            payment.status = MpesaPayment.Status.FAILED
            payment.save(
                update_fields=["status", "result_code", "result_description", "updated_at"]
            )
            return _acknowledge_callback()

        metadata = callback.get("CallbackMetadata", {})
        items = metadata.get("Item", []) if isinstance(metadata, dict) else []
        values = {
            str(item.get("Name")): item.get("Value")
            for item in items
            if isinstance(item, dict) and item.get("Name")
        } if isinstance(items, list) else {}
        try:
            received_amount = Decimal(str(values["Amount"]))
            received_phone = normalize_mpesa_phone(values["PhoneNumber"])
        except (KeyError, InvalidOperation, ValueError):
            payment.status = MpesaPayment.Status.REVIEW
            payment.result_description = "Successful callback had missing or invalid payment metadata."
            payment.save(
                update_fields=["status", "result_description", "updated_at"]
            )
            logger.error("M-Pesa payment requires review (appointment_id=%s).", payment.appointment_id)
            return _acknowledge_callback()

        receipt_number = values.get("MpesaReceiptNumber")
        if (
            received_amount != Decimal(payment.amount)
            or received_phone != payment.phone_number.lstrip("+")
            or not receipt_number
        ):
            payment.status = MpesaPayment.Status.REVIEW
            payment.result_description = "M-Pesa callback amount, phone, or receipt did not match the payment request."
            payment.save(
                update_fields=["status", "result_description", "updated_at"]
            )
            logger.error("M-Pesa callback mismatch (appointment_id=%s).", payment.appointment_id)
            return _acknowledge_callback()

        payment.receipt_number = str(receipt_number)
        if (
            payment.expires_at <= timezone.now()
            or payment.appointment.booking_status != Appointment.Status.PENDING
        ):
            payment.status = MpesaPayment.Status.REVIEW
            payment.result_description = (
                "Payment was received after the booking hold expired or the appointment changed; admin review is required."
            )
            logger.error("Late or cancelled M-Pesa payment requires review (appointment_id=%s).", payment.appointment_id)
        else:
            payment.status = MpesaPayment.Status.PAID
        payment.save(
            update_fields=[
                "status",
                "result_code",
                "result_description",
                "receipt_number",
                "updated_at",
            ]
        )

    return _acknowledge_callback()
