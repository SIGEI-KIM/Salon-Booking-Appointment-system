import logging
import smtplib

from django.conf import settings
from django.core.mail import send_mail

from .models import SalonSettings


logger = logging.getLogger(__name__)


def send_confirmation_email(appointment):
    recipient = appointment.customer.email
    if not recipient:
        logger.warning(
            "Appointment confirmation email was not sent because the customer has no email (appointment_id=%s).",
            appointment.pk,
        )
        return {
            "status": "not_sent",
            "detail": "The customer has no email address on their profile.",
        }

    if not settings.EMAIL_HOST or not settings.DEFAULT_FROM_EMAIL:
        logger.error(
            "Appointment confirmation email was not sent because SMTP is not configured (appointment_id=%s).",
            appointment.pk,
        )
        return {
            "status": "not_sent",
            "detail": "Email is not configured. Set EMAIL_HOST and DEFAULT_FROM_EMAIL in backend/.env.",
        }

    salon_settings = SalonSettings.objects.first()
    salon_name = salon_settings.salon_name if salon_settings else "Luxe Hair Studio"
    appointment_day = appointment.appointment_date.strftime("%A, %d %B %Y")
    appointment_time = appointment.start_time.strftime("%I:%M %p").lstrip("0")
    subject = f"{salon_name} appointment confirmed"
    message = (
        f"Hi {appointment.customer.full_name},\n\n"
        f"Your {salon_name} appointment is confirmed.\n"
        f"Service: {appointment.hairstyle.hairstyle_name}\n"
        f"Date: {appointment_day}\n"
        f"Time: {appointment_time}\n"
        f"Stylist: {appointment.stylist.full_name}\n\n"
        "We look forward to seeing you."
    )

    try:
        sent_count = send_mail(
            subject=subject,
            message=message,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[recipient],
            fail_silently=False,
        )
    except (smtplib.SMTPException, OSError, ValueError):
        logger.exception(
            "Appointment confirmation email failed (appointment_id=%s).",
            appointment.pk,
        )
        return {
            "status": "failed",
            "detail": "The mail server could not accept the email. Check backend logs and SMTP settings.",
        }

    if sent_count != 1:
        logger.error(
            "Mail server did not accept the appointment confirmation email (appointment_id=%s).",
            appointment.pk,
        )
        return {
            "status": "failed",
            "detail": "The mail server did not accept the confirmation email.",
        }

    return {
        "status": "accepted",
        "detail": "The confirmation email was accepted by the mail server.",
    }
