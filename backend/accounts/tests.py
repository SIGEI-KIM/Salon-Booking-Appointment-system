import re
from unittest.mock import patch

from django.core import mail
from django.contrib.auth.tokens import default_token_generator
from django.test import override_settings
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from rest_framework.test import APITestCase

from .models import User


class AuthenticationTests(APITestCase):
    def test_customer_registration(self):
        response = self.client.post("/api/auth/register/", {
            "full_name": "Test Customer",
            "email": "customer@example.com",
            "phone_number": "254700000000",
            "password": "StrongPass123!",
            "confirm_password": "StrongPass123!",
        })
        self.assertEqual(response.status_code, 201)
        self.assertEqual(User.objects.count(), 1)
        self.assertEqual(User.objects.get().role, User.Role.CUSTOMER)

    @override_settings(
        EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
        EMAIL_HOST="smtp.example.com",
        DEFAULT_FROM_EMAIL="Luxe Hair Studio <no-reply@example.com>",
        FRONTEND_URL="http://localhost:5173",
    )
    def test_password_reset_email_link_resets_password_and_cannot_be_reused(self):
        email = "reset-customer@example.com"
        user = User.objects.create_user(
            username=email,
            email=email,
            full_name="Reset Customer",
            password="OriginalPassword123!",
        )

        response = self.client.post(
            "/api/auth/password-reset/",
            {"email": email.upper()},
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(
            response.data["detail"],
            "We’ve sent you a link to your email to reset your password.",
        )
        match = re.search(
            r"http://localhost:5173/reset-password/([^/\s]+)/([^\s]+)",
            mail.outbox[0].body,
        )
        self.assertIsNotNone(match)
        uid, token = match.groups()

        reset_response = self.client.post(
            "/api/auth/password-reset/confirm/",
            {
                "uid": uid,
                "token": token,
                "new_password": "NewSecurePassword456!",
                "confirm_password": "NewSecurePassword456!",
            },
            format="json",
        )

        self.assertEqual(reset_response.status_code, 200)
        user.refresh_from_db()
        self.assertTrue(user.check_password("NewSecurePassword456!"))
        replay_response = self.client.post(
            "/api/auth/password-reset/confirm/",
            {
                "uid": uid,
                "token": token,
                "new_password": "AnotherSecurePassword789!",
                "confirm_password": "AnotherSecurePassword789!",
            },
            format="json",
        )
        self.assertEqual(replay_response.status_code, 400)

    @override_settings(
        EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
        EMAIL_HOST="smtp.example.com",
        DEFAULT_FROM_EMAIL="Luxe Hair Studio <no-reply@example.com>",
    )
    def test_password_reset_response_does_not_disclose_unknown_email(self):
        response = self.client.post(
            "/api/auth/password-reset/",
            {"email": "unknown@example.com"},
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.data["detail"],
            "We’ve sent you a link to your email to reset your password.",
        )
        self.assertEqual(len(mail.outbox), 0)

    def test_password_reset_rejects_invalid_token_and_password_mismatch(self):
        email = "reset-customer@example.com"
        user = User.objects.create_user(
            username=email,
            email=email,
            full_name="Reset Customer",
            password="OriginalPassword123!",
        )
        uid = urlsafe_base64_encode(force_bytes(user.pk))
        invalid_link_response = self.client.post(
            "/api/auth/password-reset/confirm/",
            {
                "uid": uid,
                "token": "invalid-token",
                "new_password": "NewSecurePassword456!",
                "confirm_password": "NewSecurePassword456!",
            },
            format="json",
        )
        self.assertEqual(invalid_link_response.status_code, 400)
        malformed_uid_response = self.client.post(
            "/api/auth/password-reset/confirm/",
            {
                "uid": "YQ",
                "token": "invalid-token",
                "new_password": "NewSecurePassword456!",
                "confirm_password": "NewSecurePassword456!",
            },
            format="json",
        )
        self.assertEqual(malformed_uid_response.status_code, 400)
        mismatch_response = self.client.post(
            "/api/auth/password-reset/confirm/",
            {
                "uid": uid,
                "token": default_token_generator.make_token(user),
                "new_password": "NewSecurePassword456!",
                "confirm_password": "DifferentSecurePassword789!",
            },
            format="json",
        )
        self.assertEqual(mismatch_response.status_code, 400)
        self.assertTrue(user.check_password("OriginalPassword123!"))

    @override_settings(
        EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
        EMAIL_HOST="smtp.example.com",
        DEFAULT_FROM_EMAIL="Luxe Hair Studio <no-reply@example.com>",
    )
    def test_password_reset_request_uses_same_message_when_email_is_unknown(self):
        email = "known-customer@example.com"
        User.objects.create_user(
            username=email,
            email=email,
            full_name="Known Customer",
            password="OriginalPassword123!",
        )

        known_response = self.client.post(
            "/api/auth/password-reset/",
            {"email": email},
            format="json",
        )
        unknown_response = self.client.post(
            "/api/auth/password-reset/",
            {"email": "unknown@example.com"},
            format="json",
        )

        self.assertEqual(known_response.status_code, unknown_response.status_code)
        self.assertEqual(known_response.data, unknown_response.data)

    @override_settings(EMAIL_HOST="", DEFAULT_FROM_EMAIL="")
    def test_password_reset_reports_missing_email_configuration(self):
        response = self.client.post(
            "/api/auth/password-reset/",
            {"email": "unknown@example.com"},
            format="json",
        )

        self.assertEqual(response.status_code, 503)
        self.assertIn("EMAIL_HOST", response.data["detail"])

    @override_settings(GOOGLE_OAUTH_CLIENT_ID="google-client-id")
    @patch("accounts.views.id_token.verify_oauth2_token")
    def test_google_sign_up_creates_customer_and_returns_tokens(self, verify_token):
        verify_token.return_value = {
            "email": "google.customer@example.com",
            "email_verified": True,
            "sub": "google-subject",
            "name": "Google Customer",
        }

        response = self.client.post(
            "/api/auth/google/",
            {"credential": "valid-google-credential"},
            format="json",
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(User.objects.count(), 1)
        user = User.objects.get()
        self.assertEqual(user.email, "google.customer@example.com")
        self.assertEqual(user.full_name, "Google Customer")
        self.assertEqual(user.role, User.Role.CUSTOMER)
        self.assertFalse(user.has_usable_password())
        self.assertIn("access", response.data)
        self.assertIn("refresh", response.data)
        self.assertEqual(response.data["user"]["id"], user.id)
        verify_token.assert_called_once()

    @override_settings(GOOGLE_OAUTH_CLIENT_ID="google-client-id")
    @patch("accounts.views.id_token.verify_oauth2_token")
    def test_google_sign_in_authenticates_existing_customer(self, verify_token):
        email = "existing.customer@example.com"
        user = User.objects.create_user(
            username=email,
            email=email,
            full_name="Existing Customer",
            password="StrongPass123!",
        )
        verify_token.return_value = {
            "email": email,
            "email_verified": True,
            "sub": "existing-google-subject",
            "name": "Existing Customer",
        }

        response = self.client.post(
            "/api/auth/google/",
            {"credential": "existing-customer-google-credential"},
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(User.objects.count(), 1)
        self.assertEqual(response.data["user"]["id"], user.id)
        self.assertIn("access", response.data)
        self.assertIn("refresh", response.data)

    @override_settings(GOOGLE_OAUTH_CLIENT_ID="google-client-id")
    @patch("accounts.views.id_token.verify_oauth2_token")
    def test_google_sign_up_rejects_unverified_email(self, verify_token):
        verify_token.return_value = {
            "email": "unverified@example.com",
            "email_verified": False,
            "sub": "google-subject",
            "name": "Unverified User",
        }

        response = self.client.post(
            "/api/auth/google/",
            {"credential": "unverified-google-credential"},
            format="json",
        )

        self.assertEqual(response.status_code, 401)
        self.assertEqual(User.objects.count(), 0)

    @override_settings(GOOGLE_OAUTH_CLIENT_ID="google-client-id")
    @patch("accounts.views.id_token.verify_oauth2_token")
    def test_google_sign_up_cannot_authenticate_admin_accounts(self, verify_token):
        admin_email = "admin@example.com"
        User.objects.create_user(
            username=admin_email,
            email=admin_email,
            full_name="Salon Admin",
            password="AdminPassword123!",
            role=User.Role.ADMIN,
        )
        verify_token.return_value = {
            "email": admin_email,
            "email_verified": True,
            "sub": "google-admin-subject",
            "name": "Salon Admin",
        }

        response = self.client.post(
            "/api/auth/google/",
            {"credential": "admin-google-credential"},
            format="json",
        )

        self.assertEqual(response.status_code, 403)
        self.assertNotIn("access", response.data)
        self.assertEqual(User.objects.count(), 1)

    @override_settings(GOOGLE_OAUTH_CLIENT_ID="")
    def test_google_sign_up_requires_oauth_configuration(self):
        response = self.client.post(
            "/api/auth/google/",
            {"credential": "google-credential"},
            format="json",
        )

        self.assertEqual(response.status_code, 503)
        self.assertEqual(User.objects.count(), 0)

# Create your tests here.
