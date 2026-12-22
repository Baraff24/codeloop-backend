from collections.abc import Mapping

from rest_framework import serializers
from telemetry.models import EventStatus

from .models import Attempt, AttemptOutcome, Exercise, LearningSession


class StrictSerializer(serializers.Serializer):
    def to_internal_value(self, data):
        if isinstance(data, Mapping):
            extra = sorted(set(data) - self.fields.keys())
            if extra:
                raise serializers.ValidationError({"unknown_fields": extra})
        return super().to_internal_value(data)


class ExerciseOptionSerializer(serializers.Serializer):
    id = serializers.CharField()
    text = serializers.CharField()


class ExerciseSerializer(serializers.ModelSerializer):
    options = ExerciseOptionSerializer(many=True, read_only=True)

    class Meta:
        model = Exercise
        fields = ["id", "title", "topic", "kind", "difficulty", "prompt", "options", "base_xp"]


class ExerciseFilterSerializer(serializers.Serializer):
    topic = serializers.SlugField(required=False, max_length=60)
    difficulty = serializers.ChoiceField(choices=(1, 2, 3), required=False)


class SessionCreateSerializer(StrictSerializer):
    topic = serializers.SlugField(required=False, allow_blank=True, max_length=60, default="")


class SessionSerializer(serializers.ModelSerializer):
    started_at = serializers.DateTimeField(format="iso-8601")
    ended_at = serializers.DateTimeField(format="iso-8601", allow_null=True)

    class Meta:
        model = LearningSession
        fields = ["id", "topic", "status", "current_difficulty", "started_at", "ended_at"]


class ClosedSessionSerializer(SessionSerializer):
    session_xp_earned = serializers.IntegerField(read_only=True, min_value=0)

    class Meta(SessionSerializer.Meta):
        fields = [*SessionSerializer.Meta.fields, "session_xp_earned"]


class NextExerciseSerializer(serializers.Serializer):
    difficulty = serializers.IntegerField(min_value=1, max_value=3)
    exercise = ExerciseSerializer(allow_null=True)


class AnswerField(serializers.CharField):
    def to_internal_value(self, data):
        if not isinstance(data, str):
            raise serializers.ValidationError("Submit the answer as a string.")
        if not data.strip():
            raise serializers.ValidationError("The answer may not be blank.")
        return super().to_internal_value(data)


class AttemptCreateSerializer(StrictSerializer):
    session_id = serializers.UUIDField()
    exercise_id = serializers.UUIDField()
    submission_key = serializers.UUIDField()
    answer = AnswerField(max_length=4000, trim_whitespace=False)


class AttemptSerializer(serializers.ModelSerializer):
    session_id = serializers.UUIDField()
    exercise_id = serializers.UUIDField()
    event_id = serializers.UUIDField(source="event.id")
    # This is the acceptance snapshot, including on replay. The event endpoint reports live status.
    adaptation_status = serializers.ChoiceField(
        choices=EventStatus.choices, default=EventStatus.PENDING
    )
    received_at = serializers.DateTimeField(format="iso-8601")
    explanation = serializers.SerializerMethodField()

    def get_explanation(self, attempt) -> str:
        # The explanation gives the solution away, so only a correct answer unlocks it.
        return attempt.exercise.explanation if attempt.outcome == AttemptOutcome.CORRECT else ""

    class Meta:
        model = Attempt
        fields = [
            "id",
            "session_id",
            "exercise_id",
            "submission_key",
            "outcome",
            "feedback",
            "explanation",
            "first_completion",
            "xp_awarded",
            "event_id",
            "adaptation_status",
            "received_at",
        ]
