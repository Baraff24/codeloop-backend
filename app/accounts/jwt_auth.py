from datetime import timedelta
from uuid import UUID, uuid4

import jwt
from django.conf import settings
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac
from drf_spectacular.extensions import OpenApiAuthenticationExtension
from rest_framework.authentication import BaseAuthentication, get_authorization_header
from rest_framework.exceptions import AuthenticationFailed

from .models import JWTSession

ALGORITHM = "HS256"
ISSUER = "codeloop"
ACCESS_AUDIENCE = "codeloop-api"
REFRESH_AUDIENCE = "codeloop-refresh"
ACCESS_LIFETIME = timedelta(minutes=5)
REFRESH_LIFETIME = timedelta(days=7)


def signing_key():
    return salted_hmac(
        "codeloop.jwt.signing",
        "v1",
        secret=settings.CODELOOP_JWT_SIGNING_KEY or settings.SECRET_KEY,
        algorithm="sha256",
    ).digest()


def issue_token(session, audience, now, expires_at, token_id):
    return jwt.encode(
        {
            "iss": ISSUER,
            "aud": audience,
            "sub": str(session.user_id),
            "sid": str(session.pk),
            "jti": str(token_id),
            "iat": now,
            "exp": expires_at,
        },
        signing_key(),
        algorithm=ALGORITHM,
    )


def decode_token(token, audience):
    return jwt.decode(
        token,
        signing_key(),
        algorithms=[ALGORITHM],
        issuer=ISSUER,
        audience=audience,
        options={"require": ["iss", "aud", "sub", "sid", "jti", "iat", "exp"]},
    )


def issue_pair(session):
    now = timezone.now()
    access = issue_token(
        session, ACCESS_AUDIENCE, now, min(now + ACCESS_LIFETIME, session.expires_at), uuid4()
    )
    refresh = issue_token(session, REFRESH_AUDIENCE, now, session.expires_at, session.refresh_id)
    return access, refresh


def is_current_session(session):
    return (
        session is not None
        and session.user.is_active
        and constant_time_compare(session.auth_hash, session.user.get_session_auth_hash())
    )


def get_locked_refresh_session(token):
    if not token:
        return None
    try:
        claims = decode_token(token, REFRESH_AUDIENCE)
        session_id = UUID(claims["sid"])
        refresh_id = UUID(claims["jti"])
    except jwt.InvalidTokenError, ValueError, TypeError, AttributeError:
        return None
    # Match the current refresh ID under the row lock so only one rotation can succeed.
    session = (
        JWTSession.objects.select_for_update(of=("self",))
        .select_related("user")
        .filter(pk=session_id, refresh_id=refresh_id, expires_at__gt=timezone.now())
        .first()
    )
    return session if session and str(session.user_id) == claims["sub"] else None


class JWTAuthentication(BaseAuthentication):
    def authenticate(self, request):
        header = get_authorization_header(request).split()
        if not header or header[0].lower() != b"bearer":
            return None
        if len(header) != 2:
            raise AuthenticationFailed("Provide a single Bearer access token.")
        try:
            claims = decode_token(header[1], ACCESS_AUDIENCE)
            session_id = UUID(claims["sid"])
        except (jwt.InvalidTokenError, ValueError, TypeError, AttributeError) as error:
            raise AuthenticationFailed("The access token is invalid or expired.") from error

        session = (
            JWTSession.objects.select_related("user")
            .filter(pk=session_id, expires_at__gt=timezone.now())
            .first()
        )
        if not is_current_session(session) or str(session.user_id) != claims["sub"]:
            raise AuthenticationFailed("The sign-in has expired.")
        return session.user, session

    def authenticate_header(self, request):
        return "Bearer"


class JWTAuthenticationScheme(OpenApiAuthenticationExtension):
    target_class = JWTAuthentication
    name = "bearerAuth"

    def get_security_definition(self, auto_schema):
        return {"type": "http", "scheme": "bearer", "bearerFormat": "JWT"}
