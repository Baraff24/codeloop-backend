from datetime import timedelta
from pathlib import Path

from decouple import Csv, config

# Use decouple to use environment variables

SECRET_KEY = config("SECRET_KEY")

DEBUG = config("DEBUG", default=False, cast=bool)

ALLOWED_HOSTS = config("DJANGO_ALLOWED_HOSTS", default="localhost,127.0.0.1", cast=Csv())

# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent.parent
LOG_ROOT = Path(config("LOG_ROOT", default=str(BASE_DIR / "logs")))
LOG_ROOT.mkdir(parents=True, exist_ok=True)

# Application definition

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.admin",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "rest_framework_simplejwt.token_blacklist",
    "django.contrib.sites",
    "allauth",
    "allauth.account",
    "dj_rest_auth",
    "dj_rest_auth.registration",
    "drf_spectacular",
    "corsheaders",
    # dj-rest-auth registration imports these models. OAuth providers are unregistered.
    "allauth.socialaccount",
    "accounts",
    "learning",
    "gamification",
    "telemetry",
    "adaptation",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "allauth.account.middleware.AccountMiddleware",
]

ROOT_URLCONF = "core.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "../templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

AUTHENTICATION_BACKENDS = [
    # Preserve the backend used by existing Django sessions. New login forms use email.
    "django.contrib.auth.backends.ModelBackend",
    "allauth.account.auth_backends.AuthenticationBackend",
]

WSGI_APPLICATION = "core.wsgi.application"
ASGI_APPLICATION = "core.asgi.application"

# Database
# https://docs.djangoproject.com/en/4.1/ref/settings/#databases

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "HOST": config("DB_HOSTNAME"),
        "PORT": config("DB_PORT", cast=int),
        "NAME": config("DB_NAME"),
        "USER": config("DB_USERNAME"),
        "PASSWORD": config("DB_PASSWORD"),
    }
}

CSRF_TRUSTED_ORIGINS = config("DJANGO_CSRF_TRUSTED_ORIGINS", default="", cast=Csv())

SERVE_MEDIA = False

CORS_ALLOWED_ORIGINS = config("DJANGO_CORS_ALLOWED_ORIGINS", default="", cast=Csv())

SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

# Custom auth user model
AUTH_USER_MODEL = "accounts.User"

# Password validation
# https://docs.djangoproject.com/en/4.1/ref/settings/#auth-password-validators

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.CommonPasswordValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.NumericPasswordValidator",
    },
]

REST_FRAMEWORK = {
    "DATETIME_FORMAT": "%d-%m-%Y %H:%M",
    "DEFAULT_AUTHENTICATION_CLASSES": ["dj_rest_auth.jwt_auth.JWTCookieAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
        "accounts.permissions.IsActiveAndVerified",
    ],
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 25,
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
}

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,  # Keep Django's default loggers
    "formatters": {
        "verbose": {
            "format": "{levelname} {asctime} {module} {message}",
            "style": "{",
        },
        "simple": {
            "format": "{levelname} {message}",
            "style": "{",
        },
    },
    "handlers": {
        "console": {
            "level": "DEBUG",  # Minimum log level to console
            "class": "logging.StreamHandler",
            "formatter": "verbose",
            "stream": "ext://sys.stdout",  # Send everything to stdout
        },
        "file": {
            "level": "WARNING",  # Write logs warning or higher to file
            "class": "logging.FileHandler",
            "filename": LOG_ROOT / "django.log",
            "formatter": "verbose",
        },
    },
    "root": {
        "handlers": ["console"],  # Log of all loggers to console
        "level": "INFO",  # Minimum log level for the root logger
    },
    "loggers": {
        "django": {
            "handlers": ["console"],
            "level": "INFO",
            "propagate": False,
        },
        "django.db.backends": {
            "handlers": ["console"],
            "level": "ERROR",  # Log only error messages
            "propagate": False,
        },
        "celery": {
            "handlers": ["console"],
            "level": "INFO",  # Celery log level
            "propagate": False,
        },
        "accounts": {
            "handlers": ["console", "file"],
            "level": "INFO",  # or 'DEBUG' for more logs (testing)
            "propagate": False,
        },
    },
}

# Spectacular settings
SPECTACULAR_SETTINGS = {
    "TITLE": "CodeLoop API",
    "DESCRIPTION": "Adaptive programming practice, feedback and progress.",
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
    "ENUM_NAME_OVERRIDES": {
        "ExerciseDifficulty": "learning.models.DIFFICULTY_CHOICES",
        "LearningSessionStatus": "learning.models.SessionStatus",
        "LearningEventStatus": "telemetry.models.EventStatus",
        "ReadinessStatus": ["ready", "unavailable"],
    },
}

# Email
EMAIL_BACKEND = config("EMAIL_BACKEND", default="django.core.mail.backends.smtp.EmailBackend")
EMAIL_HOST = config("EMAIL_HOST", "localhost")
EMAIL_HOST_PASSWORD = config("EMAIL_HOST_PASSWORD", "")
EMAIL_HOST_USER = config("EMAIL_HOST_USER", "")
EMAIL_PORT = int(config("EMAIL_PORT", 587))
EMAIL_USE_SSL = config("EMAIL_USE_SSL", default=False, cast=bool)
EMAIL_USE_TLS = config("EMAIL_USE_TLS", default=not EMAIL_USE_SSL, cast=bool)
EMAIL_TIMEOUT = config("EMAIL_TIMEOUT", default=10, cast=int)
DEFAULT_FROM_EMAIL = (
    config("DEFAULT_FROM_EMAIL", default="") or EMAIL_HOST_USER or "webmaster@localhost"
)

SITE_ID = config("SITE_ID", default=1, cast=int)

# Internationalization
# https://docs.djangoproject.com/en/4.1/topics/i18n/
LANGUAGE_CODE = "en-us"

TIME_ZONE = "UTC"

USE_I18N = True

USE_TZ = True

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

ACCOUNT_LOGOUT_ON_GET = False
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
ACCOUNT_UNIQUE_EMAIL = True
ACCOUNT_SIGNUP_FIELDS = ["username*", "email*", "password1*", "password2*"]
ACCOUNT_EMAIL_VERIFICATION = "mandatory"
REST_AUTH = {
    "LOGIN_SERIALIZER": "accounts.serializers.EmailLoginSerializer",
    "PASSWORD_RESET_SERIALIZER": "accounts.serializers.BrowserPasswordResetSerializer",
    "PASSWORD_RESET_CONFIRM_SERIALIZER": (
        "accounts.serializers.BrowserPasswordResetConfirmSerializer"
    ),
    "REGISTER_SERIALIZER": "accounts.serializers.BrowserRegisterSerializer",
    "JWT_TOKEN_CLAIMS_SERIALIZER": "accounts.serializers.BrowserTokenObtainPairSerializer",
    "TOKEN_MODEL": None,
    "SESSION_LOGIN": False,
    "USE_JWT": True,
    "JWT_AUTH_REFRESH_COOKIE": "codeloop_jwt_refresh",
    "JWT_AUTH_REFRESH_COOKIE_PATH": "/api/v1/auth/",
    "JWT_AUTH_HTTPONLY": True,
    "JWT_AUTH_SAMESITE": "Lax",
}
SIMPLE_JWT = {
    "SIGNING_KEY": config("CODELOOP_JWT_SIGNING_KEY", default="") or SECRET_KEY,
    "ISSUER": "codeloop",
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=5),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=7),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "CHECK_REVOKE_TOKEN": True,
}
ACCOUNT_LOGIN_METHODS = {"email"}
# redirect to the login page in case of authentication failure
ACCOUNT_EMAIL_CONFIRMATION_EXPIRE_DAYS = 1
ACCOUNT_CONFIRM_EMAIL_ON_GET = True
LOGIN_URL = config("LOGIN_URL", default="account_login")
LOGIN_REDIRECT_URL = config("LOGIN_REDIRECT_URL", default="swagger-ui")

# Shared storage paths match the volumes served by Caddy.
MEDIA_URL = "/media/"
MEDIA_ROOT = config("MEDIA_ROOT", default=str(BASE_DIR / "media"))
STATIC_URL = "/static/"
STATIC_ROOT = config("STATIC_ROOT", default=str(BASE_DIR / "staticfiles"))

CELERY_BROKER_URL = config("CELERY_BROKER_URL", default="redis://redis:6379/0")
CELERY_RESULT_BACKEND = config("CELERY_RESULT_BACKEND", default="redis://redis:6379/0")
CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP = True
CELERY_BROKER_TRANSPORT_OPTIONS = {
    "socket_connect_timeout": 0.15,
    "socket_timeout": 0.15,
    "retry_on_timeout": False,
}
CELERY_BEAT_SCHEDULE = {
    "flush-expired-tokens": {
        "task": "celery_tasks.tasks.flush_expired_tokens",
        "schedule": 86400.0,
    },
    "recover-pending-learning-events": {
        "task": "adaptation.tasks.recover_pending_events",
        "schedule": 10.0,
        "options": {"expires": 10},
    },
}
