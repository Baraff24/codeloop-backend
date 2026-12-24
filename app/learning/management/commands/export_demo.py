import json
from uuid import NAMESPACE_URL, uuid5

from django.core.management.base import BaseCommand

from learning.content_v1 import CONTENT
from learning.models import Exercise
from learning.serializers import ExerciseSerializer


class Command(BaseCommand):
    help = "Export only the eight demo exercises for the offline simulator. Includes private answer data."

    def handle(self, **options):
        rows = []
        for key in CONTENT:
            exercise = Exercise.objects.get(
                pk=uuid5(NAMESPACE_URL, f"codeloop-demo/python-basics/v1/{key}")
            )
            rows.append(
                dict(
                    exercise=ExerciseSerializer(exercise).data,
                    answers=exercise.answer_spec,
                    feedback=exercise.feedback_by_option,
                    explanation=exercise.explanation,
                    hints=list(exercise.hints.order_by("order").values("order", "content")),
                )
            )
        self.stdout.write(json.dumps(rows, indent=2, default=str))
