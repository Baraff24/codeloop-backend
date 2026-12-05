from adaptation.serializers import AdaptationDecisionSerializer
from learning.serializers import StrictSerializer
from rest_framework import serializers

from .models import EventKind, EventStatus, LearningEvent


class EventFilterSerializer(serializers.Serializer):
    session_id = serializers.UUIDField(required=True)
    exercise_id = serializers.UUIDField(required=False)


class EventCreateSerializer(StrictSerializer):
    session_id = serializers.UUIDField()
    exercise_id = serializers.UUIDField()
    event_key = serializers.UUIDField()
    kind = serializers.ChoiceField(choices=[EventKind.HINT_REQUESTED])
    payload = serializers.DictField(required=False, default=dict, help_text="An empty JSON object.")

    def validate_payload(self, value):
        if value:
            raise serializers.ValidationError("A hint request does not accept additional data.")
        return value


class EventAcceptedSerializer(serializers.ModelSerializer):
    status = serializers.ChoiceField(choices=EventStatus.choices)

    class Meta:
        model = LearningEvent
        fields = ["id", "status", "sequence_number"]


class EventSerializer(serializers.ModelSerializer):
    session_id = serializers.UUIDField()
    exercise_id = serializers.UUIDField()
    received_at = serializers.DateTimeField(format="iso-8601")
    processed_at = serializers.DateTimeField(format="iso-8601", allow_null=True)
    blocked_by_event_id = serializers.UUIDField(allow_null=True)
    decision = AdaptationDecisionSerializer(allow_null=True)

    class Meta:
        model = LearningEvent
        fields = [
            "id",
            "session_id",
            "exercise_id",
            "kind",
            "sequence_number",
            "status",
            "received_at",
            "processed_at",
            "blocked_by_event_id",
            "decision",
        ]
