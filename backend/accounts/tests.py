from datetime import datetime, timedelta
import re
from unittest.mock import patch

from django.contrib.auth.tokens import default_token_generator
from django.test import override_settings
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
import requests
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
        MAILJET_API_KEY="mailjet_test_key",
        MAILJET_API_SECRET="mailjet_test_secret",
        DEFAULT_FROM_EMAIL="Appointment SMTP <appointments@example.com>",
        MAILJET_FROM_EMAIL="Luxe Hair Studio <no-reply@example.com>",
        FRONTEND_URL="http://localhost:5173",
    )
    @patch("accounts.views.requests.post")
    def test_password_reset_mailjet_link_resets_password_and_cannot_be_reused(
        self, mailjet_post
    ):
        email = "reset-customer@example.com"
        user = User.objects.create_user(
            username=email,
            email=email,
            full_name="Reset Customer",
            password="OriginalPassword123!",
        )
        mailjet_post.return_value.raise_for_status.return_value = None
        mailjet_post.return_value.json.return_value = {
            "Messages": [{"Status": "success"}]
        }

        response = self.client.post(
            "/api/auth/password-reset/",
            {"email": email.upper()},
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.data["detail"],
            "We’ve sent you a link to your email to reset your password.",
        )
        mailjet_post.assert_called_once()
        request_url = mailjet_post.call_args.args[0]
        request_options = mailjet_post.call_args.kwargs
        self.assertEqual(request_url, "https://api.mailjet.com/v3.1/send")
        self.assertEqual(
            request_options["auth"],
            ("mailjet_test_key", "mailjet_test_secret"),
        )
        message_payload = request_options["json"]["Messages"][0]
        self.assertEqual(message_payload["To"], [{"Email": email}])
        self.assertEqual(
            message_payload["From"],
            {"Email": "no-reply@example.com", "Name": "Luxe Hair Studio"},
        )
        match = re.search(
            r"http://localhost:5173/reset-password/([^/\s]+)/([^\s]+)",
            message_payload["TextPart"],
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
        MAILJET_API_KEY="mailjet_test_key",
        MAILJET_API_SECRET="mailjet_test_secret",
        MAILJET_FROM_EMAIL="Luxe Hair Studio <no-reply@example.com>",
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

    def test_password_reset_token_expires_after_five_minutes(self):
        email = "reset-customer@example.com"
        user = User.objects.create_user(
            username=email,
            email=email,
            full_name="Reset Customer",
            password="OriginalPassword123!",
        )
        uid = urlsafe_base64_encode(force_bytes(user.pk))
        issued_at = datetime(2026, 12, 4, 12, 0, 0)
        with patch.object(default_token_generator, "_now", return_value=issued_at):
            token = default_token_generator.make_token(user)

        with patch.object(
            default_token_generator,
            "_now",
            return_value=issued_at + timedelta(seconds=300),
        ):
            self.assertTrue(default_token_generator.check_token(user, token))

        with patch.object(
            default_token_generator,
            "_now",
            return_value=issued_at + timedelta(seconds=301),
        ):
            response = self.client.post(
                "/api/auth/password-reset/confirm/",
                {
                    "uid": uid,
                    "token": token,
                    "new_password": "NewSecurePassword456!",
                    "confirm_password": "NewSecurePassword456!",
                },
                format="json",
            )

        self.assertEqual(response.status_code, 400)
        self.assertTrue(user.check_password("OriginalPassword123!"))

    @override_settings(
        MAILJET_API_KEY="mailjet_test_key",
        MAILJET_API_SECRET="mailjet_test_secret",
        MAILJET_FROM_EMAIL="Luxe Hair Studio <no-reply@example.com>",
    )
    @patch("accounts.views.requests.post")
    def test_password_reset_request_uses_same_message_when_email_is_unknown(
        self, mailjet_post
    ):
        email = "known-customer@example.com"
        User.objects.create_user(
            username=email,
            email=email,
            full_name="Known Customer",
            password="OriginalPassword123!",
        )
        mailjet_post.return_value.raise_for_status.return_value = None
        mailjet_post.return_value.json.return_value = {
            "Messages": [{"Status": "success"}]
        }

        known_response = self.client.post(
            "/api/auth/password-reset/",
            {"email": email},
            format="json",
        )
        self.assertEqual(known_response.status_code, 200)
        self.assertEqual(mailjet_post.call_count, 1)
        mailjet_post.reset_mock()
        unknown_response = self.client.post(
            "/api/auth/password-reset/",
            {"email": "unknown@example.com"},
            format="json",
        )

        self.assertEqual(known_response.status_code, unknown_response.status_code)
        self.assertEqual(known_response.data, unknown_response.data)
        mailjet_post.assert_not_called()

    @override_settings(
        MAILJET_API_KEY="",
        MAILJET_API_SECRET="",
        DEFAULT_FROM_EMAIL="",
        MAILJET_FROM_EMAIL="",
    )
    def test_password_reset_reports_missing_mailjet_configuration(self):
        response = self.client.post(
            "/api/auth/password-reset/",
            {"email": "unknown@example.com"},
            format="json",
        )

        self.assertEqual(response.status_code, 503)
        self.assertIn("MAILJET_API_KEY", response.data["detail"])
        self.assertIn("MAILJET_API_SECRET", response.data["detail"])
        self.assertIn("MAILJET_FROM_EMAIL", response.data["detail"])

    @override_settings(
        MAILJET_API_KEY="mailjet_test_key",
        MAILJET_API_SECRET="mailjet_test_secret",
        DEFAULT_FROM_EMAIL="Appointment SMTP <appointments@example.com>",
        MAILJET_FROM_EMAIL="",
    )
    @patch("accounts.views.requests.post")
    def test_password_reset_requires_mailjet_sender_instead_of_default_sender(
        self, mailjet_post
    ):
        response = self.client.post(
            "/api/auth/password-reset/",
            {"email": "unknown@example.com"},
            format="json",
        )

        self.assertEqual(response.status_code, 503)
        self.assertIn("MAILJET_FROM_EMAIL", response.data["detail"])
        mailjet_post.assert_not_called()

    @override_settings(
        MAILJET_API_KEY="mailjet_test_key",
        MAILJET_API_SECRET="mailjet_test_secret",
        MAILJET_FROM_EMAIL="Luxe Hair Studio <no-reply@example.com>",
    )
    @patch("accounts.views.requests.post")
    def test_password_reset_reports_mailjet_http_failure(self, mailjet_post):
        email = "reset-customer@example.com"
        User.objects.create_user(
            username=email,
            email=email,
            full_name="Reset Customer",
            password="OriginalPassword123!",
        )
        mailjet_post.return_value.raise_for_status.side_effect = requests.HTTPError(
            "Mailjet rejected the request"
        )

        response = self.client.post(
            "/api/auth/password-reset/",
            {"email": email},
            format="json",
        )

        self.assertEqual(response.status_code, 503)
        self.assertEqual(
            response.data["detail"],
            "Unable to send password reset email. Please try again later.",
        )
        self.assertNotIn("mailjet_test_secret", str(response.data))

    @override_settings(
        MAILJET_API_KEY="mailjet_test_key",
        MAILJET_API_SECRET="mailjet_test_secret",
        MAILJET_FROM_EMAIL="Luxe Hair Studio <no-reply@example.com>",
    )
    @patch("accounts.views.requests.post")
    def test_password_reset_reports_mailjet_message_level_failure(self, mailjet_post):
        email = "reset-customer@example.com"
        User.objects.create_user(
            username=email,
            email=email,
            full_name="Reset Customer",
            password="OriginalPassword123!",
        )
        mailjet_post.return_value.raise_for_status.return_value = None
        mailjet_post.return_value.json.return_value = {
            "Messages": [{"Status": "error"}]
        }

        response = self.client.post(
            "/api/auth/password-reset/",
            {"email": email},
            format="json",
        )

        self.assertEqual(response.status_code, 503)
        self.assertEqual(
            response.data["detail"],
            "Unable to send password reset email. Please try again later.",
        )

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
