from uuid import uuid4

from adaptation.models import AdaptationDecision, ResponseStatus
from adaptation.tasks import process_learning_event
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from rest_framework.test import APIClient

from learning.models import Exercise, LearningSession
from learning.services import submit_attempt

from .test_tutor import TOPIC, exercise, student


class GuidedPracticeTests(TestCase):
    def setUp(self):
        self.user = student("reader")
        self.client = APIClient()
        self.client.force_authenticate(self.user)
        self.session = LearningSession.objects.create(user=self.user, topic=TOPIC)
        self.detail = reverse("learning:session-detail", args=[self.session.pk])
        self.next = reverse("learning:next-exercise", args=[self.session.pk])
        self.level = reverse("learning:choose-level", args=[self.session.pk])

    def answer(self, item, answer="a"):
        return submit_attempt(self.user, self.session.pk, item.pk, answer, uuid4())[0].event

    def propose(self):
        self.target = exercise("Next", difficulty=2)
        for i in range(3):
            event = self.answer(exercise(str(i)))
        process_learning_event.run(event.pk)
        decision = AdaptationDecision.objects.get(event=event)
        self.assertEqual(decision.response_status, ResponseStatus.PENDING)
        self.url = reverse("respond-decision", args=[decision.pk])
        return decision

    def respond(self, choice):
        return self.client.post(self.url, {"choice": choice}, format="json")

    def test_choice_is_owned_idempotent_and_restored(self):
        d = self.propose()
        restored = self.client.get(self.detail).data
        self.assertEqual(restored["current_difficulty"], 1)
        self.assertEqual(restored["pending_proposal"]["id"], str(d.id))
        self.client.force_authenticate(student("someone"))
        self.assertEqual(self.respond("ACCEPT").status_code, 404)
        self.client.force_authenticate(self.user)
        self.assertEqual(self.respond("OTHER").status_code, 400)
        for _ in range(2):
            result = self.respond("ACCEPT")
            self.assertEqual(result.data["current_difficulty"], 2)
            self.assertIsNone(result.data["pending_proposal"])
        self.assertEqual(self.respond("DECLINE").status_code, 409)
        d.refresh_from_db()
        self.assertEqual(d.responded_after_sequence, 3)
        self.assertIsNotNone(d.responded_at)

    def test_decline_and_pending_events(self):
        d = self.propose()
        event = self.answer(exercise("four"))
        self.assertEqual(self.respond("DECLINE").data["code"], "EVENTS_PENDING")
        process_learning_event.run(event.pk)
        self.assertEqual(AdaptationDecision.objects.filter(response_status="PENDING").count(), 1)
        self.assertEqual(self.respond("DECLINE").data["current_difficulty"], 1)
        d.refresh_from_db()
        self.assertEqual(d.response_status, "DECLINED")
        self.assertEqual(d.responded_after_sequence, 4)

    def test_archived_target_expires(self):
        d = self.propose()
        self.target.is_active = False
        self.target.save(update_fields=["is_active"])
        self.assertEqual(self.respond("ACCEPT").data["current_difficulty"], 1)
        d.refresh_from_db()
        self.assertEqual(d.response_status, "EXPIRED")

    def test_close_expires_proposal(self):
        d = self.propose()
        self.client.post(reverse("learning:session-close", args=[self.session.pk]))
        d.refresh_from_db()
        self.assertEqual(d.response_status, "EXPIRED")
        self.assertEqual(self.respond("ACCEPT").status_code, 409)

    def test_open_excluded_and_continuation_after_assisted_success(self):
        current = exercise("only", hints=1)
        higher = exercise("higher", difficulty=2)
        data = self.client.get(self.next, {"current_exercise_id": str(current.pk)}).data
        self.assertIsNone(data["exercise"])
        self.assertEqual(data["reason_code"], "CURRENT_ONLY")
        self.assertEqual(
            self.client.post(self.level, {"difficulty": 2}, format="json").status_code, 409
        )
        for _ in range(3):
            event = self.answer(current, "b")
        process_learning_event.run(event.pk)
        self.assertEqual(event.decision.action, "OFFER_HINT")
        self.assertIsNone(event.decision.hint_id)
        request = self.client.post(
            reverse("telemetry:event-list"),
            {
                "session_id": str(self.session.pk),
                "exercise_id": str(current.pk),
                "kind": "HINT_REQUESTED",
                "event_key": str(uuid4()),
            },
            format="json",
        )
        process_learning_event.run(request.data["id"])
        self.assertEqual(AdaptationDecision.objects.get(event_id=request.data["id"]).hint.order, 1)
        process_learning_event.run(self.answer(current).pk)
        data = self.client.get(self.next).data
        self.assertEqual(data["alternatives"][0]["id"], str(higher.pk))
        self.assertEqual(
            self.client.post(self.level, {"difficulty": 2}, format="json").data[
                "current_difficulty"
            ],
            2,
        )

    def test_off_level_errors_do_not_reduce_target(self):
        self.session.current_difficulty = 2
        self.session.save()
        exercise("easy")
        item = exercise("advanced", difficulty=3)
        for _ in range(6):
            event = self.answer(item, "b")
        process_learning_event.run(event.pk)
        self.assertIsNone(self.client.get(self.detail).data["pending_proposal"])

    def test_code_and_feedback_stay_separate(self):
        call_command("seed_codeloop")
        item = Exercise.objects.get(title__startswith="06.")
        data = self.client.get(reverse("learning:exercise-detail", args=[item.pk])).data
        self.assertIn("\n\nprint", data["code_snippet"])
        for key in ["explanation", "feedback_by_option", "answer_spec", "hints"]:
            self.assertNotIn(key, data)
        self.session.topic = item.topic
        self.session.save()
        self.assertNotEqual(
            self.answer(item, "a").attempt.feedback, self.answer(item, "c").attempt.feedback
        )
        self.assertIn("default", self.answer(item, "b").attempt.feedback)

    def test_selected_start_controls_level_and_scope(self):
        item = exercise("Start", difficulty=2)
        url = reverse("learning:session-list")
        data = {"starting_exercise_id": str(item.pk)}
        self.assertEqual(
            self.client.post(url, {**data, "topic": "other"}, format="json").status_code, 404
        )
        self.assertEqual(
            self.client.post(url, {**data, "current_difficulty": 3}, format="json").status_code, 400
        )
        started = self.client.post(url, data, format="json").data
        self.assertEqual((started["current_difficulty"], started["topic"]), (2, TOPIC))

    def test_closed_session_never_prompts_from_late_work(self):
        exercise("Next", difficulty=2)
        for i in range(3):
            event = self.answer(exercise(str(i)))
        self.client.post(reverse("learning:session-close", args=[self.session.pk]))
        process_learning_event.run(event.pk)
        self.assertEqual(event.decision.response_status, "NOT_REQUIRED")
