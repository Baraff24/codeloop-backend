from learning.models import Hint
from rest_framework import serializers

from .models import AdaptationDecision


class ReleasedHintSerializer(serializers.ModelSerializer):
    class Meta:
        model = Hint
        fields = ["id", "order", "content"]


class AdaptationDecisionSerializer(serializers.ModelSerializer):
    hint = ReleasedHintSerializer(allow_null=True)
    next_exercise_id = serializers.UUIDField(allow_null=True)
    responded_at = serializers.DateTimeField(format="iso-8601", allow_null=True)
    created_at = serializers.DateTimeField(format="iso-8601")

    class Meta:
        model = AdaptationDecision
        fields = [
            "id",
            "response_status",
            "responded_at",
            "reason_code",
            "action",
            "rule_code",
            "policy_version",
            "reason",
            "evidence",
            "previous_difficulty",
            "new_difficulty",
            "hint",
            "next_exercise_id",
            "created_at",
        ]
