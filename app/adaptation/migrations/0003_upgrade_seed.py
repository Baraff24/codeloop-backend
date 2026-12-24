from uuid import NAMESPACE_URL, uuid5

from django.db import migrations
from learning.content_v1 import CONTENT, teaching_fields


def migrate(apps, schema_editor):
    exercise = apps.get_model("learning", "Exercise")
    for key in CONTENT:
        pk = uuid5(NAMESPACE_URL, f"codeloop-demo/python-basics/v1/{key}")
        row = exercise.objects.filter(pk=pk, code_snippet="", topic="python-basics").first()
        if row and "\n\n" in row.prompt:
            exercise.objects.filter(pk=pk).update(**teaching_fields(key, row.prompt))
    decisions = apps.get_model("adaptation", "AdaptationDecision").objects
    changes = decisions.filter(action__in=["RAISE_DIFFICULTY", "LOWER_DIFFICULTY"])
    changes.update(response_status="LEGACY")
    sessions = apps.get_model("learning", "LearningSession").objects
    for decision in changes.select_related("event").order_by("event__sequence_number").iterator():
        sessions.filter(pk=decision.event.session_id).update(
            last_choice_sequence=decision.event.sequence_number,
            last_choice_at=decision.event.received_at,
        )


def reverse_upgrade(apps, schema_editor):
    exercise = apps.get_model("learning", "Exercise")
    for row in exercise.objects.exclude(code_snippet="").iterator():
        exercise.objects.filter(pk=row.pk).update(
            prompt=row.prompt + "\n\n" + row.code_snippet, code_snippet=""
        )
    decisions = apps.get_model("adaptation", "AdaptationDecision").objects
    decisions.filter(action="OFFER_HINT").update(action="NO_CHANGE")


class Migration(migrations.Migration):
    dependencies = [("adaptation", "0002_guided_practice")]
    operations = [migrations.RunPython(migrate, reverse_upgrade)]
