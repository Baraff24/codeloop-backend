from dj_rest_auth.jwt_auth import CookieTokenRefreshSerializer, JWTCookieAuthentication
from dj_rest_auth.serializers import LoginSerializer
from rest_framework import serializers
from rest_framework.exceptions import AuthenticationFailed

from .models import User
from .permissions import has_verified_email


class EmailLoginSerializer(LoginSerializer):
    username = None
    email = serializers.EmailField()
    password = serializers.CharField(
        trim_whitespace=False, write_only=True, style={"input_type": "password"}
    )


class VerifiedEmailTokenRefreshSerializer(CookieTokenRefreshSerializer):
    def extract_refresh_token(self):
        token = super().extract_refresh_token()
        # Reuse Simple JWT's account and password checks before it rotates the refresh token.
        user = JWTCookieAuthentication().get_user(self.token_class(token))
        if not has_verified_email(user):
            raise AuthenticationFailed("Your email is not verified.")
        return token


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
