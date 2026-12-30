from collections import Counter
from contextlib import redirect_stdout
from io import StringIO
from urllib.parse import urlsplit
from uuid import NAMESPACE_URL, uuid4, uuid5

from django.core.management import call_command
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from gamification.models import ExerciseProgress
from rest_framework.test import APIClient

from learning.catalogue import TOPICS
from learning.catalogue.lesson import Completion
from learning.management.commands.seed_codeloop import catalogue
from learning.models import Exercise, ExerciseKind, Hint, LearningSession
from learning.services import submit_attempt

from .test_tutor import student


class LessonTests(SimpleTestCase):
    def test_examples(self):
        # Only run reviewed, source-controlled examples in tests. No DB or learner input.
        for topic, lessons in TOPICS.items():
            for lesson in lessons:
                with self.subTest(topic=topic, lesson=lesson.key):
                    fields = lesson.fields()
                    code = fields["code_snippet"]
                    if isinstance(lesson, Completion):
                        self.assertEqual(code.count("___"), 1)
                        answers = fields["answer_spec"]["accepted_answers"]
                        examples = [code.replace("___", answer) for answer in answers]
                        expected = lesson.output
                        self.assertIn(expected, fields["prompt"])
                    else:
                        self.assertNotIn("___", code)
                        options = {o["id"]: o["text"] for o in fields["options"]}
                        expected = options[fields["answer_spec"]["correct_option"]]
                        examples = [code]
                    for example in examples:
                        with redirect_stdout(StringIO()) as output:
                            exec(compile(example, lesson.key, "exec"), {})
                        self.assertEqual(output.getvalue(), expected + "\n")

    def test_balanced_modules_and_feedback(self):
        entries = list(catalogue())
        self.assertEqual(len(entries), 120)
        self.assertEqual(len({pk for pk, _, _ in entries}), 120)
        for field in ("title", "code_snippet"):
            self.assertEqual(len({row[field] for _, row, _ in entries}), 120)
        distribution = Counter()
        for _, row, hints in entries:
            with self.subTest(title=row["title"]):
                distribution[row["topic"], row["difficulty"], row["kind"]] += 1
                self.assertEqual(row["base_xp"], 10 * row["difficulty"])
                self.assertTrue(row["skill"] and row["explanation"])
                self.assertEqual(len(set(hints)), 2)
                if row["kind"] == ExerciseKind.CODE_QUIZ:
                    options = row["options"]
                    self.assertEqual(len({o["text"] for o in options}), 3)
                    self.assertEqual(
                        set(row["feedback_by_option"]),
                        {o["id"] for o in options} - {row["answer_spec"]["correct_option"]},
                    )
        self.assertEqual(
            distribution,
            {
                (topic, level, kind): 2
                for topic in TOPICS
                for level in (1, 2, 3)
                for kind in ExerciseKind
            },
        )


class SeedTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_codeloop")
        cls.user = student("catalogue")

    def test_seed_keeps_progress_and_archives(self):
        pk = uuid5(NAMESPACE_URL, "codeloop-demo/python-basics/v1/arithmetic")
        session = LearningSession.objects.create(user=self.user, topic="python-basics")
        attempt, _ = submit_attempt(self.user, session.pk, pk, "b", uuid4())
        self.assertEqual(attempt.xp_awarded, 10)
        archived = Exercise.objects.filter(topic="loops").first()
        archived.is_active = False
        archived.save(update_fields=["is_active"])
        before = set(Hint.objects.values_list("pk", flat=True))
        self.assertEqual(len(before), 240)
        call_command("seed_codeloop")
        self.assertEqual(Exercise.objects.count(), 120)
        self.assertEqual(before, set(Hint.objects.values_list("pk", flat=True)))
        archived.refresh_from_db()
        self.assertFalse(archived.is_active)
        retry, _ = submit_attempt(self.user, session.pk, pk, "b", uuid4())
        self.assertEqual(retry.xp_awarded, 0)
        self.assertEqual(ExerciseProgress.objects.get(user=self.user).xp_awarded, 10)

    def test_paginated_catalogue_and_topic_filter(self):
        client = APIClient()
        client.force_authenticate(self.user)
        url = reverse("learning:exercise-list")
        path = url
        ids = []
        while path:
            page = client.get(path).data
            self.assertEqual(page["count"], 120)
            for item in page["results"]:
                self.assertFalse(
                    {"answer_spec", "explanation", "feedback_by_option", "hints"} & item.keys()
                )
                ids.append(item["id"])
            self.assertLessEqual(len(ids), 120)
            path = url + "?" + urlsplit(page["next"]).query if page["next"] else None
        self.assertEqual(len(set(ids)), 120)
        page = client.get(url, {"topic": "loops", "difficulty": 2}).data
        self.assertEqual(page["count"], 4)
        self.assertTrue(
            all(i["topic"] == "loops" and i["difficulty"] == 2 for i in page["results"])
        )
