from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse

from config.settings import _default_trusted_origins


class LoginTests(TestCase):
    def test_login_page_renders_in_persian_rtl(self):
        response = self.client.get(reverse("accounts:login"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'dir="rtl"')
        self.assertContains(response, "نام کاربری")
        self.assertContains(response, "ورود")

    def test_login_redirects_to_dashboard(self):
        User.objects.create_user(username="shop", password="test-pass-123")
        response = self.client.post(
            reverse("accounts:login"),
            {"username": "shop", "password": "test-pass-123"},
        )
        self.assertRedirects(response, reverse("ledger:dashboard"))

    def test_wrong_password_shows_error(self):
        User.objects.create_user(username="shop", password="test-pass-123")
        response = self.client.post(
            reverse("accounts:login"),
            {"username": "shop", "password": "wrong-pass"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "نام کاربری یا رمز عبور اشتباه است")

    def test_dashboard_requires_login(self):
        response = self.client.get(reverse("ledger:dashboard"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("accounts:login"), response.url)


class CsrfTrustedOriginsTests(TestCase):
    """Regression: local proxies/AV tools injecting X-Forwarded-Proto: https
    used to make Django expect an https origin and reject http://localhost
    form posts with «Origin checking failed»."""

    def test_dev_origins_trusted_in_debug(self):
        self.assertIn("http://localhost:8000", _default_trusted_origins(True))
        self.assertIn("http://127.0.0.1:8000", _default_trusted_origins(True))

    def test_dev_origins_not_added_in_production(self):
        self.assertEqual(_default_trusted_origins(False), [])

    @override_settings(DEBUG=True)
    def test_login_post_with_injected_proxy_header(self):
        User.objects.create_user(username="shop", password="test-pass-123")
        response = self.client.post(
            reverse("accounts:login"),
            {"username": "shop", "password": "test-pass-123"},
            HTTP_HOST="localhost:8000",
            HTTP_ORIGIN="http://localhost:8000",
            HTTP_X_FORWARDED_PROTO="https",
        )
        self.assertRedirects(response, reverse("ledger:dashboard"))
