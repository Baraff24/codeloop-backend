from uuid import uuid4

from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.db import models

from .constants import GENDER_CHOICES, NONE, PENDING_COMPLETE_DATA, STATUS_CHOICES


class User(AbstractUser):
    """
    Custom user model that extends the default Django user model.
    Fields:
    - username, password, email (inherited)
    - first_name: User's first name
    - last_name: User's last name
    - telephone: Unique phone number for the user
    - gender: User's gender
    - status: User's status in the system
    """

    first_name = models.CharField(max_length=30, blank=True)
    last_name = models.CharField(max_length=150, blank=True)
    telephone = models.CharField(max_length=20, unique=True, blank=True, null=True)
    gender = models.CharField(max_length=10, choices=GENDER_CHOICES, default=NONE)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=PENDING_COMPLETE_DATA)

    def __str__(self):
        return f"{self.get_full_name() or self.username} - {self.email}"


class JWTSession(models.Model):
    """Server-side state for refresh rotation and immediate revocation."""

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    refresh_id = models.UUIDField(default=uuid4, editable=False)
    auth_hash = models.CharField(max_length=64, editable=False)
    expires_at = models.DateTimeField(db_index=True)
