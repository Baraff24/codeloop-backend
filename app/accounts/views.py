from dj_rest_auth.jwt_auth import get_refresh_view
from dj_rest_auth.serializers import UserDetailsSerializer
from dj_rest_auth.views import LoginView, LogoutView
from django.middleware.csrf import get_token
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from drf_spectacular.extensions import OpenApiAuthenticationExtension
from drf_spectacular.utils import extend_schema, extend_schema_view, inline_serializer
from rest_framework import generics, serializers, status
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

from .constants import COMPLETE, PENDING_COMPLETE_DATA
from .models import User
from .permissions import IsActiveAndVerified, IsActiveAndVerifiedAndComplete, IsSuperuserOrSelf
from .serializers import (
    BrowserLoginResponseSerializer,
    CompleteProfileSerializer,
    UserSerializer,
    VerifiedEmailTokenRefreshSerializer,
)


class JWTBearerScheme(OpenApiAuthenticationExtension):
    # The API uses a refresh cookie. Protected requests accept access tokens in the header.
    target_class = "dj_rest_auth.jwt_auth.JWTCookieAuthentication"
    name = "jwtAuth"
    priority = 1

    def get_security_definition(self, auto_schema):
        return {"type": "http", "scheme": "bearer", "bearerFormat": "JWT"}


@extend_schema(
    responses=inline_serializer("CSRFToken", fields={"csrf_token": serializers.CharField()})
)
@never_cache
@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def csrf_token(request):
    return Response({"csrf_token": get_token(request)})


@extend_schema_view(
    post=extend_schema(responses={200: BrowserLoginResponseSerializer, 400: None, 403: None})
)
@method_decorator([never_cache, csrf_protect], name="dispatch")
class JWTLoginView(LoginView):
    """Sign in with an email address and password."""

    authentication_classes = []

    def get_response(self):
        response = super().get_response()
        response.data["session_id"] = self.access_token["sid"]
        return response


@extend_schema_view(
    post=extend_schema(
        responses={
            200: inline_serializer(
                "JWTRefresh",
                fields={
                    "access": serializers.CharField(),
                    "access_expiration": serializers.DateTimeField(),
                    "session_id": serializers.CharField(),
                    "user": UserDetailsSerializer(),
                },
            ),
            401: None,
            403: None,
        }
    )
)
@method_decorator([never_cache, csrf_protect], name="dispatch")
class JWTRefreshView(get_refresh_view()):
    serializer_class = VerifiedEmailTokenRefreshSerializer


@extend_schema_view(
    post=extend_schema(
        request=None,
        responses={
            200: inline_serializer("JWTLogout", fields={"detail": serializers.CharField()}),
            401: None,
            403: None,
        },
    )
)
@method_decorator([never_cache, csrf_protect], name="dispatch")
class JWTLogoutView(LogoutView):
    """Blacklist the refresh token and clear its cookie."""

    http_method_names = ["post", "options"]
    authentication_classes = []


class UsersListAPI(generics.ListAPIView):
    """
    Return a list of all users.
    Only superusers can access this endpoint.
    """

    pagination_class = None
    permission_classes = [IsAuthenticated, IsActiveAndVerifiedAndComplete]
    serializer_class = UserSerializer
    queryset = User.objects.all()

    def list(self, request, *args, **kwargs):
        # Check if the user is superuser, otherwise deny access
        if not request.user.is_superuser:
            raise PermissionDenied("You do not have permission to view this resource.")
        return super().list(request, *args, **kwargs)


class UserDetailAPI(generics.RetrieveUpdateDestroyAPIView):
    """
    Retrieve, update, or delete a user instance.
    Only superusers or the user itself can perform these actions.
    When deleting, the user is set as inactive rather than being removed.
    """

    permission_classes = [IsAuthenticated, IsActiveAndVerifiedAndComplete, IsSuperuserOrSelf]
    serializer_class = UserSerializer
    queryset = User.objects.all()

    def perform_destroy(self, instance):
        # Instead of deleting the user, set is_active to False
        instance.is_active = False
        instance.save()


class CompleteProfileAPI(generics.UpdateAPIView):
    """
    Allows a user with PENDING_COMPLETE_DATA status to complete their profile.
    Once completed, the user's status is set to COMPLETE.
    """

    permission_classes = [IsAuthenticated, IsActiveAndVerified]
    serializer_class = CompleteProfileSerializer
    queryset = User.objects.all()

    def get_object(self):
        # The object is the authenticated user
        user = self.request.user
        if not isinstance(user, User):
            # If the user is not an instance of User, raise an error
            raise PermissionDenied("You do not have permission to complete this action.")
        return user

    def update(self, request, *args, **kwargs):
        user = self.get_object()
        if user.status != PENDING_COMPLETE_DATA:
            # If the user's status is not PENDING_COMPLETE_DATA, raise an error
            return Response(
                {"error": f"The user {user}, has already completed the profile."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        super().update(request, *args, **kwargs)
        return Response({"user_status": COMPLETE}, status=status.HTTP_200_OK)

    def perform_update(self, serializer):
        # Update user's data and set status to COMPLETE
        serializer.save(status=COMPLETE)

    def patch(self, request, *args, **kwargs):
        # Completion requires every profile field, even when PATCH is used.
        kwargs["partial"] = False
        return self.update(request, *args, **kwargs)
