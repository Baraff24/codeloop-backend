from dj_rest_auth.serializers import TokenSerializer
from dj_rest_auth.views import LoginView
from django.contrib.auth import login, logout
from django.middleware.csrf import get_token
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import serializers, status
from rest_framework.authentication import SessionAuthentication
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from .serializers import EmailLoginSerializer


@extend_schema_view(
    post=extend_schema(responses={200: TokenSerializer, 400: None}),
)
class EmailTokenLoginAPI(LoginView):
    """Exchange a verified email address and password for an API token."""

    serializer_class = EmailLoginSerializer


class BrowserSessionSerializer(serializers.Serializer):
    authenticated = serializers.BooleanField()
    csrf_token = serializers.CharField()


# SessionAuthentication checks CSRF after authentication. Login must check anonymous requests too.
@method_decorator([never_cache, csrf_protect], name="dispatch")
class BrowserSessionAPI(APIView):
    authentication_classes = [SessionAuthentication]
    permission_classes = [AllowAny]

    @staticmethod
    def session_response(request):
        return Response(
            {
                "authenticated": request.user.is_authenticated,
                "csrf_token": get_token(request),
            }
        )


class BrowserSessionStatusAPI(BrowserSessionAPI):
    @extend_schema(responses=BrowserSessionSerializer)
    def get(self, request):
        return self.session_response(request)


class BrowserSessionLoginAPI(BrowserSessionAPI):
    @extend_schema(
        request=EmailLoginSerializer,
        responses={200: BrowserSessionSerializer, 400: None, 403: None},
    )
    def post(self, request):
        serializer = EmailLoginSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        login(request, serializer.validated_data["user"])
        # Django rotates the CSRF secret on login. Return a token for the new secret.
        return self.session_response(request)


class BrowserSessionLogoutAPI(BrowserSessionAPI):
    @extend_schema(request=None, responses={204: None, 403: None})
    def post(self, request):
        logout(request)
        return Response(status=status.HTTP_204_NO_CONTENT)
