from allauth.account.utils import user_pk_to_url_str
from dj_rest_auth.app_settings import api_settings as rest_auth_settings
from dj_rest_auth.jwt_auth import CookieTokenRefreshSerializer, JWTCookieAuthentication
from dj_rest_auth.serializers import (
    LoginSerializer,
    PasswordResetSerializer,
    UserDetailsSerializer,
)
from rest_framework import serializers
from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer
from rest_framework_simplejwt.settings import api_settings as jwt_settings
from rest_framework_simplejwt.tokens import RefreshToken

from .models import User
from .permissions import has_verified_email


class EmailLoginSerializer(LoginSerializer):
    username = None
    email = serializers.EmailField()
    password = serializers.CharField(
        trim_whitespace=False, write_only=True, style={"input_type": "password"}
    )


def frontend_password_reset_url(request, user, temp_key):
    # React serves this page on the public origin the request came through.
    return request.build_absolute_uri(f"/reset-password/{user_pk_to_url_str(user)}/{temp_key}")


class BrowserPasswordResetSerializer(PasswordResetSerializer):
    def get_email_options(self):
        return {"url_generator": frontend_password_reset_url}


class BrowserRefreshToken(RefreshToken):
    def __init__(self, token=None, verify=True):
        super().__init__(token, verify=verify)
        # Adopt the original token ID for existing cookies and keep it through rotation.
        self.payload.setdefault("sid", self[jwt_settings.JTI_CLAIM])


class BrowserTokenObtainPairSerializer(TokenObtainPairSerializer):
    token_class = BrowserRefreshToken


class BrowserLoginResponseSerializer(serializers.Serializer):
    access = serializers.CharField()
    refresh = serializers.CharField(allow_blank=True)
    session_id = serializers.CharField()
    user = UserDetailsSerializer()


class VerifiedEmailTokenRefreshSerializer(CookieTokenRefreshSerializer):
    token_class = BrowserRefreshToken

    def extract_refresh_token(self):
        token = super().extract_refresh_token()
        # Reuse Simple JWT's account and password checks before it rotates the refresh token.
        refresh = self.token_class(token)
        self.user = JWTCookieAuthentication().get_user(refresh)
        if not has_verified_email(self.user):
            raise AuthenticationFailed("Your email is not verified.")
        self.session_id = refresh["sid"]
        return token

    def validate(self, attrs):
        data = super().validate(attrs)
        data["session_id"] = self.session_id
        data["user"] = rest_auth_settings.USER_DETAILS_SERIALIZER(
            self.user, context=self.context
        ).data
        return data


class UserSerializer(serializers.ModelSerializer):
    """
    A general serializer for the User model.
    """

    class Meta:
        model = User
        fields = [
            "id",
            "username",
            "email",
            "first_name",
            "last_name",
            "telephone",
            "gender",
            "status",
        ]
        read_only_fields = ["id", "email", "status"]


class CompleteProfileSerializer(serializers.ModelSerializer):
    """
    Serializer used for profile completion.
    Only includes fields required to complete the profile.
    """

    class Meta:
        model = User
        fields = ["first_name", "last_name", "telephone", "gender"]
        extra_kwargs = {
            "first_name": {"required": True, "allow_blank": False},
            "last_name": {"required": True, "allow_blank": False},
            "telephone": {"required": True, "allow_blank": False},
            "gender": {"required": True, "allow_blank": False},
        }
