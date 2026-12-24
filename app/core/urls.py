from accounts.views import (
    BrowserEmailConfirmationView,
    JWTLoginView,
    JWTLogoutView,
    JWTRefreshView,
    csrf_token,
)
from dj_rest_auth.registration.views import (
    RegisterView,
    ResendEmailVerificationView,
    VerifyEmailView,
)
from dj_rest_auth.views import PasswordResetConfirmView, PasswordResetView
from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path
from django.views.generic import TemplateView
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView
from learning.views import RespondAPI

from .health import ReadinessAPI

confirm_email = BrowserEmailConfirmationView.as_view()

urlpatterns = [
    path("admin/", admin.site.urls),
    # React owns these paths through the public proxy. The Django origin can render a fallback.
    path(
        "email-confirmation/confirmed",
        TemplateView.as_view(
            template_name="account/email_confirmation_result.html",
            extra_context={"confirmed": True},
        ),
        name="email-confirmed",
    ),
    path(
        "email-confirmation/invalid",
        TemplateView.as_view(template_name="account/email_confirmation_result.html"),
        name="email-confirmation-invalid",
    ),
    path(
        "api/v1/",
        include(
            [
                path("schema/", SpectacularAPIView.as_view(), name="schema"),
                path(
                    "schema/swagger-ui/",
                    SpectacularSwaggerView.as_view(url_name="schema"),
                    name="swagger-ui",
                ),
                path("health/ready/", ReadinessAPI.as_view(), name="readiness"),
                path("auth/jwt/csrf/", csrf_token, name="browser-csrf"),
                path("auth/jwt/login/", JWTLoginView.as_view(), name="browser-login"),
                path("auth/jwt/refresh/", JWTRefreshView.as_view(), name="browser-refresh"),
                path("auth/jwt/logout/", JWTLogoutView.as_view(), name="browser-logout"),
                path("auth/login/", JWTLoginView.as_view(), name="rest_login"),
                path("auth/logout/", JWTLogoutView.as_view(), name="rest_logout"),
                path("auth/token/refresh/", JWTRefreshView.as_view(), name="token_refresh"),
                # Registration endpoints
                path("auth/registration/", RegisterView.as_view(), name="rest_register"),
                path(
                    "auth/registration/account-confirm-email/<str:key>/",
                    confirm_email,
                    name="account_confirm_email",
                ),
                path(
                    "auth/registration/resend-email-verification/",
                    ResendEmailVerificationView.as_view(),
                    name="resend_email_verification",
                ),
                path(
                    "auth/registration/verify-email/",
                    VerifyEmailView.as_view(),
                    name="verify_email",
                ),
                path(
                    "auth/password-reset/", PasswordResetView.as_view(), name="rest_password_reset"
                ),
                path(
                    "auth/password-reset-confirm/<str:uidb64>/<str:token>/",
                    PasswordResetConfirmView.as_view(),
                    name="password_reset_confirm",
                ),
                # HTML account flows have their own prefix to avoid the REST login route.
                path(
                    "auth/account/confirm-email/<str:key>/",
                    confirm_email,
                    name="account_confirm_email",
                ),
                path("auth/account/", include("allauth.account.urls")),
                # Keep the legacy email confirmation and password reset routes available.
                path("auth/confirm-email/<str:key>/", confirm_email),
                path(
                    "auth/",
                    include(("allauth.account.urls", "allauth"), namespace="legacy_allauth"),
                ),
                # Accounts endpoints
                path("accounts/", include("accounts.urls")),
                path(
                    "adaptation/decisions/<uuid:pk>/respond/",
                    RespondAPI.as_view(),
                    name="respond-decision",
                ),
                path("learning/", include("learning.urls")),
                path("telemetry/", include("telemetry.urls")),
                path("gamification/", include("gamification.urls")),
            ]
        ),
    ),
]

if settings.SERVE_MEDIA:
    urlpatterns += static(
        settings.MEDIA_URL,
        document_root=settings.MEDIA_ROOT,
    )
    urlpatterns += static(
        settings.STATIC_URL,
        document_root=settings.STATIC_ROOT,
    )
