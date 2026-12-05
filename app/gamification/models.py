import uuid

from django.conf import settings
from django.db import models


class ExerciseProgress(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    exercise = models.ForeignKey("learning.Exercise", on_delete=models.PROTECT)
    completed_at = models.DateTimeField(auto_now_add=True)
    xp_awarded = models.PositiveSmallIntegerField()

    class Meta:
        ordering = ["-completed_at", "id"]
        constraints = [
            models.UniqueConstraint(fields=["user", "exercise"], name="unique_exercise_completion")
        ]
