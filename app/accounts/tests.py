from base64 import b64encode
from smtplib import SMTPRecipientsRefused
from time import time
from unittest.mock import patch
from urllib.parse import urlsplit

from allauth.account.models import EmailAddress, EmailConfirmationHMAC
from allauth.socialaccount.models import SocialApp
from django.contrib.sites.models import Site
from django.test import TestCase
from django.urls import Resolver404, resolve, reverse
from rest_framework import status
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from .constants import COMPLETE, PENDING_COMPLETE_DATA
from .models import User


class UserFixtureMixin:
    def setUp(self):
        # Create a test user
        self.user = User.objects.create_user(
            username="testuser", email="test@example.com", password="testpassword"
        )
        self.user.status = COMPLETE
        self.user.save()
        EmailAddress.objects.create(
            user=self.user, email=self.user.email, verified=True, primary=True
        )
        self.client = APIClient()


class UserTests(UserFixtureMixin, TestCase):
    def test_users_list_api(self):
        # Ensure that the UsersListAPI view returns
        # a 200 status code when accessed by a superuser
        self.user.is_superuser = True
        self.user.save()
        self.client.force_authenticate(user=self.user)
        url = reverse("users-list")
        response = self.client.get(url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_user_detail_api(self):
        # Ensure that the UserDetailAPI view returns
        # a 200 status code when accessed by a superuser
        self.user.is_superuser = True
        self.user.save()
        self.client.force_authenticate(user=self.user)
        url = reverse("user-detail", args=[self.user.id])
        response = self.client.get(url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_complete_profile_api(self):
        # Ensure that the CompleteProfileAPI view updates the user's profile correctly
        self.user.status = PENDING_COMPLETE_DATA
        self.user.save()
        self.client.force_authenticate(user=self.user)
        url = reverse("complete-profile")
        data = {
            "first_name": "John",
            "last_name": "Doe",
            "telephone": "1234567890",
            "gender": "NONE",
        }
        response = self.client.put(url, data, format="json")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.user.refresh_from_db()
        self.assertEqual(self.user.first_name, "John")
        self.assertEqual(self.user.last_name, "Doe")
        self.assertEqual(self.user.telephone, "1234567890")
        self.assertEqual(self.user.status, COMPLETE)

    def test_complete_profile_api_already_completed(self):
        # Ensure that the CompleteProfileAPI view returns
        # a 400 status code if the profile is already completed
        self.user.status = COMPLETE
        self.user.save()
        self.client.force_authenticate(user=self.user)
        url = reverse("complete-profile")
        data = {
            "first_name": "John",
            "last_name": "Doe",
            "telephone": "1234567890",
            "gender": "NONE",
        }
        response = self.client.put(url, data, format="json")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_inactive_user(self):
        # Ensure that an inactive user cannot access protected views
        self.user.is_active = False
        self.user.save()
        self.client.force_authenticate(user=self.user)
        url = reverse("users-list")
        response = self.client.get(url)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)


class UserModelTests(TestCase):
    def test_user_model_str(self):
        # Ensure that the User model's __str__ method returns the expected string
        user = User(username="testuser", email="test@example.com")
        self.assertEqual(str(user), "testuser - test@example.com")


class AccountPermissionTests(UserFixtureMixin, TestCase):
    def test_anonymous_user_cannot_read_users(self):
        response = self.client.get(reverse("users-list"))
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_regular_user_cannot_list_users(self):
        self.client.force_authenticate(self.user)
        response = self.client.get(reverse("users-list"))
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_user_cannot_read_another_profile(self):
        other = User.objects.create_user(username="other", email="other@example.com")
        self.client.force_authenticate(self.user)
        response = self.client.get(reverse("user-detail", args=[other.pk]))
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_unverified_user_cannot_complete_profile(self):
        EmailAddress.objects.filter(user=self.user).update(verified=False)
        self.user.status = PENDING_COMPLETE_DATA
        self.user.save()
        self.client.force_authenticate(self.user)
        response = self.client.put(
            reverse("complete-profile"),
            {
                "first_name": "Jane",
                "last_name": "Doe",
                "telephone": "123",
                "gender": "NONE",
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_pending_profile_cannot_read_protected_details(self):
        self.user.status = PENDING_COMPLETE_DATA
        self.user.save()
        self.client.force_authenticate(self.user)
        response = self.client.get(reverse("user-detail", args=[self.user.pk]))
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_profile_response_excludes_credentials_and_privileges(self):
        self.client.force_authenticate(self.user)
        response = self.client.get(reverse("user-detail", args=[self.user.pk]))
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        for field in ("password", "is_superuser", "is_staff", "groups", "user_permissions"):
            self.assertNotIn(field, response.data)

    def test_profile_update_cannot_change_privileges_or_verified_email(self):
        self.client.force_authenticate(self.user)
        response = self.client.patch(
            reverse("user-detail", args=[self.user.pk]),
            {
                "is_superuser": True,
                "is_staff": True,
                "email": "attacker@example.com",
                "status": PENDING_COMPLETE_DATA,
                "first_name": "Jane",
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_superuser)
        self.assertFalse(self.user.is_staff)
        self.assertEqual(self.user.email, "test@example.com")
        self.assertEqual(self.user.status, COMPLETE)
        self.assertEqual(self.user.first_name, "Jane")

    def test_profile_completion_rejects_missing_fields(self):
        self.user.status = PENDING_COMPLETE_DATA
        self.user.save()
        self.client.force_authenticate(self.user)
        for method in (self.client.put, self.client.patch):
            response = method(reverse("complete-profile"), {"first_name": "Jane"}, format="json")
            self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
            self.user.refresh_from_db()
            self.assertEqual(self.user.status, PENDING_COMPLETE_DATA)
            self.assertEqual(self.user.first_name, "")

    def test_profile_completion_accepts_complete_patch(self):
        self.user.status = PENDING_COMPLETE_DATA
        self.user.save()
        self.client.force_authenticate(self.user)
        response = self.client.patch(
            reverse("complete-profile"),
            {
                "first_name": "Jane",
                "last_name": "Doe",
                "telephone": "123",
                "gender": "NONE",
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data, {"user_status": COMPLETE})
        self.user.refresh_from_db()
        self.assertEqual(self.user.status, COMPLETE)

    def test_delete_deactivates_user(self):
        self.client.force_authenticate(self.user)
        response = self.client.delete(reverse("user-detail", args=[self.user.pk]))
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_active)


def find_email_link(body, url_name):
    for word in body.split():
        if not word.startswith(("http://", "https://")):
            continue
        path = urlsplit(word).path
        try:
            match = resolve(path)
        except Resolver404:
            continue
        if match.url_name == url_name:
            return path, match.kwargs
    raise AssertionError(f"No {url_name!r} link was found in the email.")


class AuthenticationTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.password = "UniquePass!2026-for-tests"
        self.user = User.objects.create_user(
            username="authuser",
            email="auth@example.com",
            password=self.password,
            status=COMPLETE,
        )
        self.email = EmailAddress.objects.create(
            user=self.user,
            email=self.user.email,
            verified=True,
            primary=True,
        )

    def test_jwt_login_requires_email_and_password(self):
        login = reverse("rest_login")
        response = self.client.post(
            login, {"username": self.user.username, "password": self.password}, format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("email", response.data)

        response = self.client.post(
            login, {"email": self.user.email.upper(), "password": self.password}, format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(AccessToken(response.data["access"])["user_id"], str(self.user.pk))

    def test_account_api_does_not_accept_http_basic_credentials(self):
        credentials = b64encode(f"{self.user.username}:{self.password}".encode()).decode()
        self.client.credentials(HTTP_AUTHORIZATION=f"Basic {credentials}")
        response = self.client.get(reverse("user-detail", args=[self.user.pk]))
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_allauth_login_uses_email(self):
        url = reverse("account_login")
        response = self.client.post(url, {"login": self.user.username, "password": self.password})
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertNotIn("_auth_user_id", self.client.session)

        response = self.client.post(url, {"login": self.user.email, "password": self.password})
        self.assertEqual(response.status_code, status.HTTP_302_FOUND)
        self.assertEqual(self.client.session["_auth_user_id"], str(self.user.pk))

    def test_admin_login_requires_staff_email_and_password(self):
        url = reverse("admin:login")
        self.assertContains(self.client.get(url), 'type="email"')
        response = self.client.post(url, {"username": self.user.email, "password": self.password})
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertNotIn("_auth_user_id", self.client.session)

        staff = User.objects.create_superuser(
            username="staffuser", email="staff@example.com", password=self.password
        )
        response = self.client.post(url, {"username": staff.username, "password": self.password})
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertNotIn("_auth_user_id", self.client.session)

        response = self.client.post(url, {"username": staff.email, "password": self.password})
        self.assertEqual(response.status_code, status.HTTP_302_FOUND)
        self.assertEqual(self.client.session["_auth_user_id"], str(staff.pk))

    def test_oauth_routes_are_disabled_even_with_a_saved_application(self):
        existing = SocialApp.objects.create(
            provider="google", name="Dormant Google integration", client_id="test-client"
        )
        existing.sites.add(Site.objects.get_current())
        self.assertNotContains(self.client.get(reverse("account_login")), "/google/login/")
        for prefix in ("/api/v1/auth/account/", "/api/v1/auth/"):
            for route in (
                "google/login/",
                "google/login/callback/",
                "apple/login/",
                "apple/login/callback/",
                "3rdparty/signup/",
            ):
                with self.subTest(prefix=prefix, route=route):
                    self.assertEqual(
                        self.client.get(prefix + route).status_code, status.HTTP_404_NOT_FOUND
                    )

    def test_unverified_login_is_rejected(self):
        self.email.verified = False
        self.email.save()
        response = self.client.post(
            reverse("rest_login"),
            {
                "email": self.user.email,
                "password": self.password,
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_account_api_accepts_the_same_jwt_as_the_tutor(self):
        login = self.client.post(
            reverse("rest_login"),
            {"email": self.user.email, "password": self.password},
            format="json",
        )
        self.assertEqual(login.status_code, status.HTTP_200_OK, login.data)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {login.data['access']}")
        url = reverse("user-detail", args=[self.user.pk])
        self.assertEqual(self.client.get(url).status_code, status.HTTP_200_OK)
        self.assertEqual(
            self.client.get(reverse("learning:session-list")).status_code, status.HTTP_200_OK
        )

    def test_registration_email_verification_and_login(self):
        from django.core import mail

        response = self.client.post(
            reverse("rest_register"),
            {
                "username": "newuser",
                "email": "new@example.com",
                "password1": self.password,
                "password2": self.password,
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        email = EmailAddress.objects.get(email="new@example.com")
        self.assertFalse(email.verified)
        self.assertEqual(len(mail.outbox), 1)
        confirmation_url, params = find_email_link(mail.outbox[0].body, "account_confirm_email")
        key = params["key"]
        self.assertTrue(mail.outbox[0].alternatives)
        self.assertIn(confirmation_url, mail.outbox[0].alternatives[0].content)
        response = self.client.post(reverse("verify_email"), {"key": key}, format="json")
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        email.refresh_from_db()
        self.assertTrue(email.verified)
        response = self.client.post(
            reverse("rest_login"),
            {
                "email": email.email,
                "password": self.password,
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)

    def request_reset(self, client, **extra):
        from django.core import mail

        response = client.post(
            reverse("rest_password_reset"), {"email": self.user.email}, format="json", **extra
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(len(mail.outbox), 1)
        return mail.outbox[0]

    def confirm_reset(self, client, uid, token, password):
        return client.post(
            reverse("password_reset_confirm", args=[uid, token]),
            {"uid": uid, "token": token, "new_password1": password, "new_password2": password},
            format="json",
        )

    def test_password_reset_link_opens_the_frontend_and_resets(self):
        # No CSRF token: the React page posts to both endpoints without one.
        client = APIClient(enforce_csrf_checks=True)
        message = self.request_reset(client, HTTP_HOST="localhost:3000")
        link = next(word for word in message.body.split() if "/reset-password/" in word)
        parts = urlsplit(link)
        self.assertEqual((parts.scheme, parts.netloc), ("http", "localhost:3000"))
        _, page, uid, token = parts.path.split("/")
        self.assertEqual(page, "reset-password")
        html = message.alternatives[0].content
        self.assertIn(f'href="{link}"', html)
        self.assertNotIn("pixabay", html)

        new_password = "AnotherUniquePass!2026"
        response = self.confirm_reset(client, uid, token, new_password)
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(new_password))

        # A used token is as invalid as a forged or expired one.
        response = self.confirm_reset(client, uid, token, new_password)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.json(), {"token": ["Invalid value"]})
        response = self.confirm_reset(client, "zzzz", token, new_password)
        self.assertEqual(response.json(), {"uid": ["Invalid value"]})

    def assert_login_keeps_spaces(self, email, password):
        response = self.client.post(
            reverse("rest_login"), {"email": email, "password": password}, format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)

    def test_registration_stores_the_password_as_typed(self):
        password = f" {self.password} "
        response = self.client.post(
            reverse("rest_register"),
            {
                "username": "spaced",
                "email": "spaced@example.com",
                "password1": password,
                "password2": password,
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        EmailAddress.objects.filter(email="spaced@example.com").update(verified=True)
        self.assert_login_keeps_spaces("spaced@example.com", password)

    def test_password_reset_stores_the_password_as_typed(self):
        message = self.request_reset(self.client)
        link = next(word for word in message.body.split() if "/reset-password/" in word)
        uid, token = urlsplit(link).path.split("/")[2:]
        password = " AnotherUniquePass!2026 "
        response = self.confirm_reset(self.client, uid, token, password)
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assert_login_keeps_spaces(self.user.email, password)

    def test_password_reset_mail_failure_answers_like_an_unknown_address(self):
        url = reverse("rest_password_reset")
        unknown = self.client.post(url, {"email": "unknown@example.com"}, format="json")
        for error in (SMTPRecipientsRefused({self.user.email: (550, b"no")}), TimeoutError()):
            with (
                self.subTest(error=type(error).__name__),
                patch(
                    "django.core.mail.backends.locmem.EmailBackend.send_messages",
                    side_effect=error,
                ) as send,
                self.assertLogs("accounts.serializers", "ERROR") as logs,
            ):
                response = self.client.post(url, {"email": self.user.email}, format="json")
                send.assert_called_once()
                self.assertEqual(
                    (response.status_code, response.json()),
                    (unknown.status_code, unknown.json()),
                )
                output = "\n".join(logs.output)
                self.assertNotIn("/reset-password/", output)
                self.assertNotIn(self.user.email, output)

    def test_expired_password_reset_token_is_rejected(self):
        message = self.request_reset(self.client)
        link = next(word for word in message.body.split() if "/reset-password/" in word)
        uid, token = urlsplit(link).path.split("/")[2:]
        with self.settings(PASSWORD_RESET_TIMEOUT=-1):
            response = self.confirm_reset(self.client, uid, token, "AnotherUniquePass!2026")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.json(), {"token": ["Invalid value"]})

    def test_allauth_password_reset_pages_still_work(self):
        from django.core import mail

        response = self.client.post(reverse("account_reset_password"), {"email": self.user.email})
        self.assertEqual(response.status_code, status.HTTP_302_FOUND)
        path, _ = find_email_link(mail.outbox[0].body, "account_reset_password_from_key")
        self.assertIn(path, mail.outbox[0].alternatives[0].content)
        self.assertEqual(self.client.get(path, follow=True).status_code, status.HTTP_200_OK)

    def test_unknown_password_reset_email_does_not_expose_accounts(self):
        from django.core import mail

        response = self.client.post(
            reverse("rest_password_reset"),
            {
                "email": "unknown@example.com",
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(mail.outbox), 0)

    def test_email_confirmation_links_open_result_and_can_be_reopened(self):
        for path in (
            "/api/v1/auth/account/confirm-email/{key}/",
            "/api/v1/auth/confirm-email/{key}/",
            "/api/v1/auth/registration/account-confirm-email/{key}/",
        ):
            with self.subTest(path=path):
                self.email.verified = False
                self.email.save(update_fields=["verified"])
                url = path.format(key=EmailConfirmationHMAC(self.email).key)

                response = self.client.get(url, follow=True)
                self.assertRedirects(response, "/email-confirmation/confirmed")
                self.assertContains(response, "Email confirmed")
                self.email.refresh_from_db()
                self.assertTrue(self.email.verified)
                self.assertRedirects(self.client.get(url), "/email-confirmation/confirmed")
                self.assertNotIn("codeloop_jwt_refresh", response.cookies)

    def test_invalid_or_expired_email_links_open_error_result(self):
        self.email.verified = False
        self.email.save(update_fields=["verified"])
        with patch("django.core.signing.time.time", return_value=time() - 2 * 86400):
            expired_key = EmailConfirmationHMAC(self.email).key
        for key in ("invalid-key", expired_key):
            with self.subTest(key=key):
                response = self.client.get(
                    reverse("account_confirm_email", args=[key]), follow=True
                )
                self.assertRedirects(response, "/email-confirmation/invalid")
                self.assertContains(response, "Confirmation link unavailable")
        self.email.refresh_from_db()
        self.assertFalse(self.email.verified)
