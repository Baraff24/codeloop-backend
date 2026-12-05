from django.db.models import Sum
from drf_spectacular.utils import extend_schema
from learning.api import TutorView
from rest_framework import serializers
from rest_framework.response import Response

from .models import ExerciseProgress


class CompletionSerializer(serializers.ModelSerializer):
    exercise_id = serializers.UUIDField()
    exercise_title = serializers.CharField(source="exercise.title")
    completed_at = serializers.DateTimeField(format="iso-8601")

    class Meta:
        model = ExerciseProgress
        fields = ["exercise_id", "exercise_title", "completed_at", "xp_awarded"]


class ProgressSerializer(serializers.Serializer):
    total_xp = serializers.IntegerField()
    count = serializers.IntegerField()
    next = serializers.URLField(allow_null=True)
    previous = serializers.URLField(allow_null=True)
    results = CompletionSerializer(many=True)


class ProgressAPI(TutorView):
    @extend_schema(responses=ProgressSerializer)
    def get(self, request):
        completions = ExerciseProgress.objects.filter(user=request.user).select_related("exercise")
        total_xp = completions.aggregate(total=Sum("xp_awarded", default=0))["total"]
        page = self.paginate_queryset(completions)
        results = CompletionSerializer(page, many=True).data
        response = self.get_paginated_response(results)
        return Response({"total_xp": total_xp, **response.data})
