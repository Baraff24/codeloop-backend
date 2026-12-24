import uuid

from django.db import models


class ResponseStatus(models.TextChoices):
    NOT_REQUIRED = "NOT_REQUIRED"
    PENDING = "PENDING"
    ACCEPTED = "ACCEPTED"
    DECLINED = "DECLINED"
    EXPIRED = "EXPIRED"
    LEGACY = "LEGACY"


class AdaptationAction(models.TextChoices):
    NO_CHANGE = "NO_CHANGE", "No change"
    OFFER_HINT = "OFFER_HINT", "Offer hint"
    SHOW_HINT = "SHOW_HINT", "Show hint"
    LOWER_DIFFICULTY = "LOWER_DIFFICULTY", "Lower difficulty"
    RAISE_DIFFICULTY = "RAISE_DIFFICULTY", "Raise difficulty"


DIFFICULTY_CHANGES = (AdaptationAction.LOWER_DIFFICULTY, AdaptationAction.RAISE_DIFFICULTY)


class AdaptationDecision(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    event = models.OneToOneField(
        "telemetry.LearningEvent", on_delete=models.CASCADE, related_name="decision"
    )
    action = models.CharField(max_length=16, choices=AdaptationAction)
    rule_code = models.CharField(max_length=8)
    policy_version = models.CharField(max_length=20)
    reason = models.CharField(max_length=200)
    reason_code = models.CharField(max_length=40, default="LEGACY")
    response_status = models.CharField(
        max_length=16, choices=ResponseStatus, default=ResponseStatus.NOT_REQUIRED
    )
    responded_at = models.DateTimeField(null=True, editable=False)
    responded_after_sequence = models.PositiveIntegerField(null=True, editable=False)
    evidence = models.JSONField()
    previous_difficulty = models.PositiveSmallIntegerField()
    new_difficulty = models.PositiveSmallIntegerField()
    hint = models.ForeignKey("learning.Hint", on_delete=models.PROTECT, null=True, blank=True)
    next_exercise = models.ForeignKey(
        "learning.Exercise", on_delete=models.PROTECT, null=True, blank=True
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(previous_difficulty__range=(1, 3), new_difficulty__range=(1, 3)),
                name="decision_difficulties_1_to_3",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(
                        action=AdaptationAction.SHOW_HINT,
                        hint__isnull=False,
                        next_exercise__isnull=True,
                    )
                    | models.Q(
                        action__in=[AdaptationAction.NO_CHANGE, AdaptationAction.OFFER_HINT],
                        hint__isnull=True,
                        next_exercise__isnull=True,
                    )
                    | models.Q(
                        action__in=DIFFICULTY_CHANGES,
                        hint__isnull=True,
                        next_exercise__isnull=False,
                    )
                ),
                name="decision_content_matches_action",
            ),
        ]
