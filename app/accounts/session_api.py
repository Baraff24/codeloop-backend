from uuid import uuid4

from dj_rest_auth.serializers import TokenSerializer
from dj_rest_auth.views import LoginView
from django.conf import settings
from django.db import transaction
from django.middleware.csrf import get_token, rotate_token
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import serializers, status
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from .jwt_auth import (
    REFRESH_LIFETIME,
    get_locked_refresh_session,
    is_current_session,
    issue_pair,
)
from .models import JWTSession
from .permissions import has_verified_email
from .serializers import EmailLoginSerializer

REFRESH_COOKIE = "codeloop_refresh"
REFRESH_COOKIE_PATH = "/api/v1/auth/jwt/"


@extend_schema_view(
    post=extend_schema(responses={200: TokenSerializer, 400: None}),
)
class EmailTokenLoginAPI(LoginView):
    """Exchange a verified email address and password for an API token."""

    serializer_class = EmailLoginSerializer


class BrowserCSRFSerializer(serializers.Serializer):
    csrf_token = serializers.CharField()


class BrowserUserSerializer(serializers.Serializer):
    id = serializers.CharField(source="pk")
    username = serializers.CharField()
    email = serializers.EmailField()


class BrowserJWTSerializer(BrowserCSRFSerializer):
    access = serializers.CharField()
    session_id = serializers.UUIDField()
    user = BrowserUserSerializer()


def token_response(request, session):
    access, refresh = issue_pair(session)
    serializer = BrowserJWTSerializer(
        {
            "access": access,
            "csrf_token": get_token(request),
            "session_id": session.pk,
            "user": session.user,
        }
    )
    response = Response(serializer.data)
    response.set_cookie(
        REFRESH_COOKIE,
        refresh,
        path=REFRESH_COOKIE_PATH,
        expires=session.expires_at,
        secure=settings.SESSION_COOKIE_SECURE,
        httponly=True,
        samesite="Lax",
    )
    return response


# Cookie-based credential operations require CSRF protection even without access authentication.
@method_decorator([never_cache, csrf_protect], name="dispatch")
class BrowserJWTAPI(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]


class BrowserCSRFAPI(BrowserJWTAPI):
    @extend_schema(responses=BrowserCSRFSerializer)
    def get(self, request):
        return Response({"csrf_token": get_token(request)})


class BrowserJWTLoginAPI(BrowserJWTAPI):
    @extend_schema(
        request=EmailLoginSerializer, responses={200: BrowserJWTSerializer, 400: None, 403: None}
    )
    def post(self, request):
        serializer = EmailLoginSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        user = serializer.validated_data["user"]
        if not user.is_active or not has_verified_email(user):
            raise PermissionDenied("Use an active account with a verified email address.")

        with transaction.atomic():
            previous = get_locked_refresh_session(request.COOKIES.get(REFRESH_COOKIE))
            if previous:
                previous.delete()
            session = JWTSession.objects.create(
                user=user,
                auth_hash=user.get_session_auth_hash(),
                expires_at=timezone.now() + REFRESH_LIFETIME,
            )
            rotate_token(request)
            return token_response(request, session)


class BrowserJWTRefreshAPI(BrowserJWTAPI):
    @extend_schema(request=None, responses={200: BrowserJWTSerializer, 401: None, 403: None})
    @transaction.atomic
    def post(self, request):
        session = get_locked_refresh_session(request.COOKIES.get(REFRESH_COOKIE))
        if not is_current_session(session) or not has_verified_email(session.user):
            # A stale request must not overwrite the cookie set by a successful concurrent refresh.
            return Response(
                {"detail": "The sign-in has expired."}, status=status.HTTP_401_UNAUTHORIZED
            )

        session.refresh_id = uuid4()
        session.save(update_fields=["refresh_id"])
        return token_response(request, session)


class BrowserJWTLogoutAPI(BrowserJWTAPI):
    @extend_schema(request=None, responses={204: None, 403: None})
    @transaction.atomic
    def post(self, request):
        session = get_locked_refresh_session(request.COOKIES.get(REFRESH_COOKIE))
        if session:
            session.delete()
        response = Response(status=status.HTTP_204_NO_CONTENT)
        response.delete_cookie(REFRESH_COOKIE, path=REFRESH_COOKIE_PATH, samesite="Lax")
        return response
