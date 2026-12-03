from unittest.mock import patch

from django.test import override_settings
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
