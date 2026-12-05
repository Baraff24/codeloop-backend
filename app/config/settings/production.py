from decouple import Csv, config

from .base import *  # noqa: F403
from .base import REST_AUTH as BASE_REST_AUTH

DEBUG = False
SERVE_MEDIA = False
ALLOWED_HOSTS = config("DJANGO_ALLOWED_HOSTS", cast=Csv())
SECURE_SSL_REDIRECT = True
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
REST_AUTH = {**BASE_REST_AUTH, "JWT_AUTH_SECURE": True}
SECURE_HSTS_SECONDS = config("SECURE_HSTS_SECONDS", default=31536000, cast=int)
SECURE_HSTS_INCLUDE_SUBDOMAINS = config("SECURE_HSTS_INCLUDE_SUBDOMAINS", default=True, cast=bool)
SECURE_HSTS_PRELOAD = config("SECURE_HSTS_PRELOAD", default=True, cast=bool)
