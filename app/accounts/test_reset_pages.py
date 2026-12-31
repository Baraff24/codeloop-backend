from unittest.mock import patch

from django.core import mail
from django.core.cache import cache
from django.test import Client, TestCase
from django.urls import reverse

from .models import User
from .tests import find_email_link


class ResetPageTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user(
            username="student", email="student@example.org", password="PreviousPass!2026"
        )

    @patch.dict("os.environ", CODELOOP_FRONTEND_ORIGIN="https://learn.example.org/")
    def test_browser_reset_and_used_link(self):
        url = reverse("account_reset_password")
        page = self.client.get(url)
        self.assertTemplateUsed(page, "account/password_reset.html")
        self.assertContains(page, 'name="csrfmiddlewaretoken"')
        self.assertContains(page, 'href="https://learn.example.org/login"')
        sent = self.client.post(url, {"email": self.user.email}, follow=True)
        self.assertTemplateUsed(sent, "account/password_reset_done.html")
        self.assertEqual(len(mail.outbox), 1)
        link, _ = find_email_link(mail.outbox[0].body, "account_reset_password_from_key")
        self.client = Client(enforce_csrf_checks=True)
        page = self.client.get(link, secure=True, follow=True)
        self.assertContains(page, 'name="referrer" content="same-origin"')
        self.assertTemplateUsed(page, "account/password_reset_from_key.html")
        self.assertContains(page, "Save new password")
        form_url = page.request["PATH_INFO"]
        self.assertContains(page, f'action="{form_url}"')
        password = "AnotherUniquePass!2026"
        data = {
            "csrfmiddlewaretoken": page.context["csrf_token"],
            "password1": password,
            "password2": "typo",
        }
        rejected = self.client.post(form_url, data, secure=True, HTTP_ORIGIN="null")
        self.assertEqual(rejected.status_code, 403)
        invalid = self.client.post(form_url, data, secure=True, HTTP_ORIGIN="https://testserver")
        self.assertContains(invalid, "errorlist")
        self.assertNotContains(invalid, password)
        data["password2"] = password
        done = self.client.post(
            form_url, data, secure=True, HTTP_ORIGIN="https://testserver", follow=True
        )
        self.assertTemplateUsed(done, "account/password_reset_from_key_done.html")
        self.assertContains(done, 'href="https://learn.example.org/login"')
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(password))
        expired = self.client.get(link, follow=True)
        self.assertContains(expired, "Request a new link")
        self.assertNotContains(expired, 'name="password1"')
        self.assertEqual(len(mail.outbox), 1)
