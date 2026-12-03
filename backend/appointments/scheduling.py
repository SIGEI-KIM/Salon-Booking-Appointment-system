from datetime import datetime, timedelta

from django.conf import settings
from django.db.models import Q
from django.utils import timezone

from .models import Appointment, MpesaPayment


def deposit_hold_deadline(appointment):
    return appointment.deposit_hold_expires_at or (
        appointment.created_at + timedelta(minutes=settings.MPESA_PAYMENT_HOLD_MINUTES)
    )


def appointment_start_datetime(appointment):
    start = datetime.combine(appointment.appointment_date, appointment.start_time)
    return timezone.make_aware(start, timezone.get_current_timezone())


def slot_blocking_appointments(stylist, appointment_date):
    now = timezone.now()
    reservation_cutoff = now - timedelta(
        minutes=settings.MPESA_PAYMENT_HOLD_MINUTES
    )
    return (
        Appointment.objects.filter(
            stylist=stylist,
            appointment_date=appointment_date,
        )
        .filter(
            Q(booking_status=Appointment.Status.CONFIRMED)
            | Q(
                booking_status=Appointment.Status.PENDING,
                deposit_hold_expires_at__isnull=True,
                created_at__gte=reservation_cutoff,
            )
            | Q(
                booking_status=Appointment.Status.PENDING,
                deposit_hold_expires_at__gt=now,
            )
            | Q(
                booking_status=Appointment.Status.PENDING,
                mpesa_payments__status=MpesaPayment.Status.PENDING,
                mpesa_payments__expires_at__gt=now,
            )
            | Q(
                booking_status=Appointment.Status.PENDING,
                mpesa_payments__status=MpesaPayment.Status.PAID,
            )
        )
        .distinct()
    )
