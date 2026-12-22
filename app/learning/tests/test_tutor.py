from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from unittest.mock import patch
from uuid import NAMESPACE_URL, uuid4, uuid5

from adaptation.models import AdaptationAction, AdaptationDecision
from adaptation.services import process_event, recoverable_heads, requeue_failed
from adaptation.tasks import process_learning_event
from allauth.account.models import EmailAddress
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import close_old_connections, connections
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from gamification.models import ExerciseProgress
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken, RefreshToken
from telemetry.models import EventKind, EventStatus, LearningEvent

from learning.models import Attempt, Exercise, ExerciseKind, Hint, LearningSession
from learning.services import submit_attempt

TOPIC = "python"
PASSWORD = "test-student-password-318"


def student(username):
    user = get_user_model().objects.create_user(
        username=username, email=f"{username}@example.com", password=PASSWORD
    )
    EmailAddress.objects.create(user=user, email=user.email, verified=True, primary=True)
    return user


def exercise(title, *, difficulty=1, hints=0, topic=TOPIC, kind=ExerciseKind.CODE_QUIZ):
    is_quiz = kind == ExerciseKind.CODE_QUIZ
    item = Exercise.objects.create(
        title=title,
        topic=topic,
        difficulty=difficulty,
        kind=kind,
        prompt="Complete the exercise.",
        options=[{"id": "a", "text": "Right"}, {"id": "b", "text": "Wrong"}] if is_quiz else [],
        answer_spec={"correct_option": "a"} if is_quiz else {"accepted_answers": ["foo\n    bar"]},
    )
    for order in range(1, hints + 1):
        Hint.objects.create(exercise=item, order=order, content=f"Hint {order}")
    item.is_active = True
    item.save(update_fields=["is_active"])
    return item


class TutorApiTests(TestCase):
    client_class = APIClient

    def setUp(self):
        self.user = student("student")
        self.other = student("other")
        self.client.force_authenticate(self.user)
        self.exercise = exercise("Exercise one", hints=2)
        self.session = LearningSession.objects.create(user=self.user, topic=TOPIC)

    def attempt_payload(self, answer="a", **overrides):
        return {
            "session_id": str(self.session.pk),
            "exercise_id": str(self.exercise.pk),
            "submission_key": str(uuid4()),
            "answer": answer,
            **overrides,
        }

    def send_attempt(self, payload):
        return self.client.post(reverse("learning:attempt-create"), payload, format="json")

    def get_event(self, event_id):
        return self.client.get(reverse("telemetry:event-detail", args=[event_id]))

    def hint_payload(self, **overrides):
        return {
            "session_id": str(self.session.pk),
            "exercise_id": str(self.exercise.pk),
            "kind": EventKind.HINT_REQUESTED,
            "event_key": str(uuid4()),
            **overrides,
        }

    def request_hint(self, payload):
        return self.client.post(reverse("telemetry:event-list"), payload, format="json")

    def login_browser(self, browser):
        csrf = browser.get(reverse("browser-csrf")).data["csrf_token"]
        return browser.post(
            reverse("browser-login"),
            {"email": self.user.email, "password": PASSWORD},
            format="json",
            HTTP_X_CSRFTOKEN=csrf,
        )

    def test_cookie_operations_require_csrf_and_tutor_writes_require_bearer(self):
        browser = APIClient(enforce_csrf_checks=True)
        login_url = reverse("browser-login")
        refresh_url = reverse("browser-refresh")
        logout_url = reverse("browser-logout")
        session_url = reverse("learning:session-list")
        credentials = {"email": self.user.email, "password": PASSWORD}
        self.assertEqual(browser.post(login_url, credentials, format="json").status_code, 403)

        csrf = browser.get(reverse("browser-csrf")).data["csrf_token"]
        rejected = browser.post(
            login_url,
            {"username": self.user.username, "password": PASSWORD},
            format="json",
            HTTP_X_CSRFTOKEN=csrf,
        )
        self.assertEqual(rejected.status_code, 400)
        self.assertIn("email", rejected.data)
        login = self.login_browser(browser)
        self.assertEqual(login.status_code, 200, login.data)
        self.assertEqual(login.data["refresh"], "")
        self.assertNotIn("sessionid", login.cookies)
        self.assertEqual(login.data["user"]["username"], self.user.username)
        self.assertTrue(login.cookies["codeloop_jwt_refresh"]["httponly"])
        self.assertEqual(login.cookies["codeloop_jwt_refresh"]["samesite"], "Lax")
        self.assertEqual(login.cookies["codeloop_jwt_refresh"]["path"], "/api/v1/auth/")
        self.assertEqual(browser.post(refresh_url).status_code, 403)
        self.assertEqual(browser.post(logout_url).status_code, 403)
        self.assertEqual(browser.post(session_url, {}, format="json").status_code, 401)

        browser.credentials(HTTP_AUTHORIZATION=f"Bearer {login.data['access']}")
        self.assertEqual(
            browser.post(session_url, {"topic": TOPIC}, format="json").status_code, 201
        )

    def test_refresh_rotates_and_logout_blacklists_the_refresh_cookie(self):
        browser = APIClient(enforce_csrf_checks=True)
        login = self.login_browser(browser)
        csrf = browser.get(reverse("browser-csrf")).data["csrf_token"]
        refresh_url = reverse("browser-refresh")
        logout_url = reverse("browser-logout")
        tutor_url = reverse("learning:session-list")
        original_refresh = login.cookies["codeloop_jwt_refresh"].value
        refresh = browser.post(refresh_url, HTTP_X_CSRFTOKEN=csrf)
        self.assertEqual(refresh.status_code, 200, refresh.data)
        self.assertIn("access", refresh.data)
        self.assertNotIn("refresh", refresh.data)
        self.assertTrue(login.data["session_id"])
        self.assertEqual(refresh.data["session_id"], login.data["session_id"])
        self.assertEqual(refresh.data["user"], login.data["user"])
        self.assertNotEqual(refresh.cookies["codeloop_jwt_refresh"].value, original_refresh)

        replay = APIClient(enforce_csrf_checks=True)
        replay.cookies["codeloop_jwt_refresh"] = original_refresh
        replay_csrf = replay.get(reverse("browser-csrf")).data["csrf_token"]
        rejected = replay.post(refresh_url, HTTP_X_CSRFTOKEN=replay_csrf)
        self.assertEqual(rejected.status_code, 401)
        self.assertNotIn("codeloop_jwt_refresh", rejected.cookies)
        replay.credentials(HTTP_AUTHORIZATION=f"Bearer {original_refresh}")
        self.assertEqual(replay.get(tutor_url).status_code, 401)

        current_refresh = refresh.cookies["codeloop_jwt_refresh"].value
        logout = browser.post(logout_url, HTTP_X_CSRFTOKEN=csrf)
        self.assertEqual(logout.status_code, 200)
        self.assertEqual(logout.cookies["codeloop_jwt_refresh"]["max-age"], 0)
        self.assertEqual(browser.post(refresh_url, HTTP_X_CSRFTOKEN=csrf).status_code, 401)

        replay.credentials()
        replay.cookies["codeloop_jwt_refresh"] = current_refresh
        self.assertEqual(replay.post(refresh_url, HTTP_X_CSRFTOKEN=replay_csrf).status_code, 401)
        # Logout revokes refresh tokens. Issued access tokens expire on their own.
        browser.credentials(HTTP_AUTHORIZATION=f"Bearer {refresh.data['access']}")
        self.assertEqual(browser.get(tutor_url).status_code, 200)

    def test_existing_refresh_cookie_gets_a_stable_sign_in_id(self):
        browser = APIClient(enforce_csrf_checks=True)
        legacy = RefreshToken.for_user(self.user)
        self.assertNotIn("sid", legacy)
        browser.cookies["codeloop_jwt_refresh"] = str(legacy)
        csrf = browser.get(reverse("browser-csrf")).data["csrf_token"]
        refresh_url = reverse("browser-refresh")

        first = browser.post(refresh_url, HTTP_X_CSRFTOKEN=csrf)
        second = browser.post(refresh_url, HTTP_X_CSRFTOKEN=csrf)
        self.assertEqual(first.status_code, 200, first.data)
        self.assertEqual(second.status_code, 200, second.data)
        self.assertEqual(first.data["session_id"], legacy["jti"])
        self.assertEqual(second.data["session_id"], first.data["session_id"])
        self.assertEqual(second.data["user"]["pk"], self.user.pk)

        new_login = self.login_browser(browser)
        self.assertEqual(new_login.status_code, 200, new_login.data)
        self.assertNotEqual(new_login.data["session_id"], second.data["session_id"])

    def test_jwt_expiry_and_password_changes(self):
        browser = APIClient(enforce_csrf_checks=True)
        login = self.login_browser(browser)
        csrf = browser.get(reverse("browser-csrf")).data["csrf_token"]
        expired = AccessToken(login.data["access"])
        expired.set_exp(lifetime=timedelta(seconds=-1))
        tutor_url = reverse("learning:session-list")
        browser.credentials(HTTP_AUTHORIZATION=f"Bearer {expired}")
        self.assertEqual(browser.get(tutor_url).status_code, 401)

        self.user.set_password("A-new-password-for-the-test")
        self.user.save(update_fields=["password"])
        browser.credentials(HTTP_AUTHORIZATION=f"Bearer {login.data['access']}")
        self.assertEqual(browser.get(tutor_url).status_code, 401)
        refresh = browser.post(reverse("browser-refresh"), HTTP_X_CSRFTOKEN=csrf)
        self.assertEqual(refresh.status_code, 401)

    def test_django_session_does_not_authorize_tutor_endpoints(self):
        browser = APIClient()
        browser.force_login(self.user)
        self.assertEqual(browser.get(reverse("learning:exercise-list")).status_code, 401)

    def test_unverified_users_lose_tutor_access_and_cannot_refresh(self):
        browser = APIClient(enforce_csrf_checks=True)
        login = self.login_browser(browser)
        csrf = browser.get(reverse("browser-csrf")).data["csrf_token"]
        EmailAddress.objects.filter(user=self.user).update(verified=False)
        browser.credentials(HTTP_AUTHORIZATION=f"Bearer {login.data['access']}")
        self.assertEqual(browser.get(reverse("learning:exercise-list")).status_code, 403)
        refresh = browser.post(reverse("browser-refresh"), HTTP_X_CSRFTOKEN=csrf)
        self.assertEqual(refresh.status_code, 401)

    def test_catalogue_and_next_exercise_hide_solutions_and_hints(self):
        exercise("Other topic", topic="javascript")
        exercise("Other level", difficulty=2)
        Exercise.objects.create(
            title="Draft",
            difficulty=1,
            kind=ExerciseKind.CODE_QUIZ,
            topic=TOPIC,
            prompt="A draft prompt",
            options=self.exercise.options,
            answer_spec=self.exercise.answer_spec,
        )
        response = self.client.get(
            reverse("learning:exercise-list"), {"topic": TOPIC, "difficulty": 1}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 1)
        item = response.data["results"][0]
        self.assertNotIn("answer_spec", item)
        self.assertNotIn("hints", item)
        self.assertEqual(item["options"][0], {"id": "a", "text": "Right"})
        next_url = reverse("learning:next-exercise", args=[self.session.pk])
        self.assertEqual(self.client.get(next_url).data["exercise"]["id"], str(self.exercise.pk))
        self.send_attempt(self.attempt_payload())
        self.assertIsNone(self.client.get(next_url).data["exercise"])

    def test_no_cross_user_access_or_forged_events(self):
        foreign_session = LearningSession.objects.create(user=self.other, topic=TOPIC)
        foreign = submit_attempt(self.other, foreign_session.pk, self.exercise.pk, "a", uuid4())[0]
        urls = [
            reverse("learning:session-detail", args=[foreign_session.pk]),
            reverse("learning:next-exercise", args=[foreign_session.pk]),
            reverse("telemetry:event-detail", args=[foreign.event.pk]),
        ]
        for url in urls:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(
            self.client.get(
                reverse("telemetry:event-list"), {"session_id": foreign_session.pk}
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.post(
                reverse("learning:session-close", args=[foreign_session.pk])
            ).status_code,
            404,
        )
        self.assertEqual(
            self.send_attempt(self.attempt_payload(session_id=str(foreign_session.pk))).status_code,
            404,
        )
        self.assertEqual(
            self.request_hint(self.hint_payload(session_id=str(foreign_session.pk))).status_code,
            404,
        )
        self.assertEqual(
            self.request_hint(self.hint_payload(kind=EventKind.ATTEMPT_CORRECT)).status_code, 400
        )
        self.assertEqual(
            self.request_hint(self.hint_payload(payload={"outcome": "CORRECT"})).status_code, 400
        )
        self.assertEqual(
            self.request_hint(self.hint_payload(user_id=self.other.pk)).status_code, 400
        )
        self.assertEqual(self.client.get(reverse("gamification:my-progress")).data["total_xp"], 0)

    def test_attempt_replay_retains_event_and_original_xp_after_close(self):
        submission = self.attempt_payload()
        response = self.send_attempt(submission)
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["xp_awarded"], 10)
        self.assertEqual(response.data["adaptation_status"], "PENDING")
        self.assertIsNone(self.get_event(response.data["event_id"]).data["decision"])

        close_url = reverse("learning:session-close", args=[self.session.pk])
        closed = self.client.post(close_url)
        self.assertEqual(closed.data["session_xp_earned"], 10)
        self.assertEqual(closed.data, self.client.post(close_url).data)
        duplicate = self.send_attempt(submission)
        self.assertEqual(duplicate.status_code, 200)
        self.assertEqual(duplicate.data, response.data)
        self.assertEqual(self.send_attempt({**submission, "answer": "b"}).status_code, 409)
        self.assertEqual(self.send_attempt(self.attempt_payload()).status_code, 409)
        self.assertEqual(self.request_hint(self.hint_payload()).status_code, 409)
        self.assertEqual(Attempt.objects.count(), 1)
        self.assertEqual(LearningEvent.objects.count(), 1)
        self.assertEqual(self.client.get(reverse("gamification:my-progress")).data["total_xp"], 10)

    def test_quiz_requires_option_and_completion_preserves_internal_whitespace(self):
        self.assertEqual(self.send_attempt(self.attempt_payload("invalid")).status_code, 400)
        self.assertEqual(self.send_attempt(self.attempt_payload(5)).status_code, 400)
        self.assertEqual(self.send_attempt(self.attempt_payload("x" * 32768)).status_code, 400)
        self.assertFalse(Attempt.objects.exists())

        self.exercise = exercise("Completion", kind=ExerciseKind.GUIDED_COMPLETION)
        self.assertEqual(
            self.send_attempt(self.attempt_payload("foo\n  bar")).data["outcome"], "INCORRECT"
        )
        self.assertEqual(
            self.send_attempt(self.attempt_payload(" \r\nfoo\r\n    bar ")).data["outcome"],
            "CORRECT",
        )
        self.assertEqual(
            self.send_attempt(self.attempt_payload("foo\n    bar")).data["xp_awarded"], 0
        )

    def publish_with_feedback(self, kind=ExerciseKind.CODE_QUIZ):
        item = exercise("Draft", kind=kind)
        item.pk, item.published_at, item.is_active = uuid4(), None, False
        item._state.adding = True
        key = "b" if kind == ExerciseKind.CODE_QUIZ else " bar "
        item.answer_spec = {**item.answer_spec, "feedback": {key: "Look again."}}
        item.explanation = "Because."
        item.is_active = True
        item.save()
        return item

    def test_wrong_answers_get_specific_feedback_without_the_explanation(self):
        for kind, wrong, right in [
            (ExerciseKind.CODE_QUIZ, "b", "a"),
            (ExerciseKind.GUIDED_COMPLETION, "bar\r\n", "foo\n    bar"),
        ]:
            with self.subTest(kind=kind):
                self.exercise = self.publish_with_feedback(kind)
                detail = self.client.get(
                    reverse("learning:exercise-detail", args=[self.exercise.pk])
                ).data
                self.assertNotIn("Look again.", str(detail))
                self.assertNotIn("Because.", str(detail))

                payload = self.attempt_payload(wrong)
                incorrect = self.send_attempt(payload)
                self.assertEqual(incorrect.data["feedback"], "Look again.")
                self.assertEqual(incorrect.data["explanation"], "")
                self.assertEqual(self.send_attempt(payload).data, incorrect.data)

                payload = self.attempt_payload(right)
                correct = self.send_attempt(payload)
                self.assertEqual(correct.data["feedback"], "Correct. Well done!")
                self.assertEqual(correct.data["explanation"], "Because.")
                replay = self.send_attempt(payload)
                self.assertEqual(replay.status_code, 200)
                self.assertEqual(replay.data, correct.data)

        other = self.send_attempt(self.attempt_payload("something else"))
        self.assertEqual(other.data["feedback"], "That answer does not match. Try again.")

    def test_feedback_is_validated_and_explanation_is_frozen(self):
        quiz_spec = {"correct_option": "a"}
        guided_spec = {"accepted_answers": ["x"]}
        options = self.exercise.options
        for kind, spec, feedback in [
            (ExerciseKind.CODE_QUIZ, quiz_spec, {"a": "The correct option"}),
            (ExerciseKind.CODE_QUIZ, quiz_spec, {"z": "Unknown option"}),
            (ExerciseKind.CODE_QUIZ, quiz_spec, {"b": " "}),
            (ExerciseKind.CODE_QUIZ, quiz_spec, {"b": "x" * 201}),
            (ExerciseKind.CODE_QUIZ, quiz_spec, {"b": 1}),
            (ExerciseKind.CODE_QUIZ, quiz_spec, ["b"]),
            (ExerciseKind.GUIDED_COMPLETION, guided_spec, {" x\r\n": "Accepted answer"}),
            (ExerciseKind.GUIDED_COMPLETION, guided_spec, {"  ": "Blank answer"}),
            (ExerciseKind.GUIDED_COMPLETION, guided_spec, {"y": "One", "y ": "Two"}),
        ]:
            item = Exercise(
                title="Draft",
                topic=TOPIC,
                difficulty=1,
                prompt="Prompt",
                kind=kind,
                options=options if kind == ExerciseKind.CODE_QUIZ else [],
                answer_spec={**spec, "feedback": feedback},
            )
            with self.subTest(feedback=feedback), self.assertRaises(ValidationError) as raised:
                item.full_clean()
            self.assertIn("answer_spec", raised.exception.message_dict)
        self.exercise.explanation = "Changed"
        with self.assertRaises(ValidationError):
            self.exercise.save()

    def test_feedback_with_an_unknown_kind_is_a_validation_error(self):
        for kind, spec in [
            ("", {"correct_option": "a", "feedback": {"b": "x"}}),
            ("", {"accepted_answers": [1], "feedback": {"b": "x"}}),
            ("BOGUS", {"feedback": {"b": "x"}}),
        ]:
            item = Exercise(
                title="Draft",
                topic=TOPIC,
                difficulty=1,
                prompt="Prompt",
                kind=kind,
                answer_spec=spec,
            )
            with self.subTest(spec=spec), self.assertRaises(ValidationError) as raised:
                item.full_clean()
            self.assertIn("kind", raised.exception.message_dict)

    def test_hint_request_replay_order_and_exhaustion(self):
        first_payload = self.hint_payload()
        first = self.request_hint(first_payload)
        self.assertEqual(first.status_code, 202)
        second = self.request_hint(self.hint_payload())
        third = self.request_hint(self.hint_payload())
        process_learning_event.run(third.data["id"])
        replay = self.request_hint(first_payload)
        self.assertEqual(replay.status_code, 200)
        self.assertEqual(replay.data["id"], first.data["id"])
        another = exercise("Another exercise")
        self.assertEqual(
            self.request_hint({**first_payload, "exercise_id": str(another.pk)}).status_code, 409
        )
        for response, order in [(first, 1), (second, 2)]:
            delivered = self.get_event(response.data["id"]).data
            self.assertEqual(delivered["decision"]["rule_code"], "R1")
            self.assertEqual(delivered["decision"]["hint"]["order"], order)
        self.assertEqual(self.get_event(third.data["id"]).data["decision"]["rule_code"], "R0")
        self.assertEqual(LearningEvent.objects.count(), 3)

    def test_rollback_leaves_no_reward_attempt_event_or_sequence(self):
        with patch("learning.services.LearningEvent.record", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                submit_attempt(self.user, self.session.pk, self.exercise.pk, "a", uuid4())
        self.session.refresh_from_db()
        self.assertEqual(self.session.last_event_sequence, 0)
        self.assertFalse(Attempt.objects.exists())
        self.assertFalse(ExerciseProgress.objects.exists())
        self.assertFalse(LearningEvent.objects.exists())

    def test_publication_freezes_answer_and_hints_even_after_archival(self):
        self.exercise.is_active = False
        self.exercise.save(update_fields=["is_active"])
        self.exercise.prompt = "New prompt"
        with self.assertRaises(ValidationError):
            self.exercise.save()
        with self.assertRaises(ValidationError):
            Hint.objects.create(exercise=self.exercise, order=3, content="Third")
        with self.assertRaises(ValidationError):
            self.exercise.hints.first().delete()

    def test_seed_archives_the_first_catalogue_version(self):
        old = exercise("Old arithmetic")
        v1 = uuid5(NAMESPACE_URL, "codeloop-demo/python-basics/v1/arithmetic")
        previous = Exercise.objects.create(
            pk=v1,
            title="01. Arithmetic order",
            topic="python-basics",
            difficulty=1,
            kind=ExerciseKind.CODE_QUIZ,
            prompt="Prompt",
            options=old.options,
            answer_spec=old.answer_spec,
            is_active=True,
        )
        call_command("seed_codeloop", verbosity=0)
        previous.refresh_from_db()
        old.refresh_from_db()
        self.assertFalse(previous.is_active)
        self.assertTrue(old.is_active)
        first = Exercise.objects.filter(is_active=True, topic="python-basics").first()
        self.assertEqual(first.title, "01. Arithmetic order")
        self.assertEqual(first.answer_spec["correct_option"], "b")
        self.assertIn("a", first.answer_spec["feedback"])

    @override_settings(DEBUG=True)
    def test_seed_is_idempotent_and_demo_email_is_verified(self):
        with patch.dict("os.environ", {"CODELOOP_DEMO_PASSWORD": "unique-local-demo-421!"}):
            call_command("seed_codeloop", "--demo-user", verbosity=0)
            call_command("seed_codeloop", "--demo-user", verbosity=0)
        demo_exercises = Exercise.objects.filter(title__regex=r"^\d\d\. ", is_active=True)
        self.assertEqual(demo_exercises.count(), 32)
        self.assertEqual(Exercise.objects.count(), 33)  # The 32 and this class's fixture.
        self.assertGreaterEqual(Hint.objects.filter(exercise__in=demo_exercises).count(), 64)
        self.assertTrue(
            EmailAddress.objects.filter(user__username="codeloop-demo", verified=True).exists()
        )


class AdaptationTests(TestCase):
    def setUp(self):
        self.user = student("learner")
        self.session = LearningSession.objects.create(user=self.user, topic=TOPIC)

    def submit(self, item, answer):
        return submit_attempt(self.user, self.session.pk, item.pk, answer, uuid4())[0].event

    def test_late_tasks_process_in_order_without_future_evidence_or_duplicate_decisions(self):
        item = exercise("Arithmetic", hints=2)
        events = [self.submit(item, "b") for _ in range(3)]
        events.append(self.submit(item, "a"))
        self.assertIsNone(process_event(events[-1].pk))
        process_learning_event.run(events[-1].pk)
        decisions = [AdaptationDecision.objects.get(event=event) for event in events]
        self.assertEqual([decision.rule_code for decision in decisions], ["R0", "R0", "R3", "R0"])
        self.assertEqual(decisions[2].evidence["errors_since_hint"], 3)
        self.assertEqual(decisions[2].hint.order, 1)
        self.assertEqual(process_event(events[2].pk).pk, decisions[2].pk)
        process_learning_event.run(events[2].pk)
        self.assertEqual(AdaptationDecision.objects.count(), 4)

        later = [self.submit(item, "b") for _ in range(3)]
        process_learning_event.run(later[-1].pk)
        self.assertEqual(
            [AdaptationDecision.objects.get(event=e).rule_code for e in later], ["R0", "R0", "R3"]
        )
        self.assertEqual(AdaptationDecision.objects.get(event=later[-1]).hint.order, 2)

    def test_six_errors_lower_next_level_and_preserve_open_exercise(self):
        self.session.current_difficulty = 2
        self.session.save(update_fields=["current_difficulty"])
        easier = exercise("Easier")
        current = exercise("Current", difficulty=2, hints=2)
        exercise("Unrelated", topic="other")
        errors = [self.submit(current, "b") for _ in range(6)]
        process_learning_event.run(errors[-1].pk)

        decision = AdaptationDecision.objects.get(event=errors[-1])
        self.assertEqual(decision.action, AdaptationAction.LOWER_DIFFICULTY)
        self.assertEqual(decision.rule_code, "R2")
        self.assertEqual(decision.next_exercise_id, easier.pk)
        self.assertEqual(decision.evidence["errors_since_difficulty_change"], 6)
        self.session.refresh_from_db()
        self.assertEqual(self.session.current_difficulty, 1)
        self.assertEqual(current.difficulty, 2)
        self.assertEqual(self.submit(current, "a").kind, EventKind.ATTEMPT_CORRECT)

    def test_three_distinct_unassisted_first_attempts_raise_level_then_cooldown(self):
        qualified = [exercise(f"Beginner {i}") for i in range(3)]
        assisted = exercise("Assisted", hints=1)
        intermediate = [exercise(f"Intermediate {i}", difficulty=2) for i in range(4)]
        advanced = exercise("Advanced", difficulty=3)
        client = APIClient()
        client.force_authenticate(self.user)
        request = client.post(
            reverse("telemetry:event-list"),
            {
                "session_id": str(self.session.pk),
                "exercise_id": str(assisted.pk),
                "event_key": str(uuid4()),
                "kind": EventKind.HINT_REQUESTED,
            },
            format="json",
        )
        self.assertEqual(request.status_code, 202)
        events = [
            self.submit(assisted, "a"),
            self.submit(qualified[0], "a"),
            self.submit(qualified[0], "a"),
        ]
        events.extend(self.submit(item, "a") for item in qualified[1:])
        process_learning_event.run(events[-1].pk)
        decisions = [AdaptationDecision.objects.get(event=event) for event in events]
        self.assertEqual([d.rule_code for d in decisions], ["R0", "R0", "R0", "R0", "R4"])
        self.assertEqual(decisions[-1].next_exercise_id, intermediate[0].pk)

        next_level = [self.submit(item, "a") for item in intermediate[:3]]
        process_learning_event.run(next_level[-1].pk)
        decision = AdaptationDecision.objects.get(event=next_level[-1])
        self.assertFalse(decision.evidence["cooldown_elapsed"])
        self.assertEqual(decision.evidence["first_try_completions"], 3)
        self.assertEqual(decision.rule_code, "R0")

        after_cooldown = self.submit(intermediate[-1], "a")
        LearningEvent.objects.filter(pk=after_cooldown.pk).update(
            received_at=timezone.now() + timedelta(seconds=121)
        )
        process_learning_event.run(after_cooldown.pk)
        decision = AdaptationDecision.objects.get(event=after_cooldown)
        self.assertEqual(decision.next_exercise_id, advanced.pk)
        self.assertEqual(decision.new_difficulty, 3)

    def test_difficulty_needs_compatible_catalogue_and_a_level_within_bounds(self):
        item = exercise("Beginner", hints=1)
        events = [self.submit(item, "b") for _ in range(6)]
        process_learning_event.run(events[-1].pk)
        self.assertEqual(AdaptationDecision.objects.get(event=events[-1]).rule_code, "R0")

        self.session.current_difficulty = 3
        self.session.save(update_fields=["current_difficulty"])
        events = [self.submit(exercise(f"Advanced {i}", difficulty=3), "a") for i in range(3)]
        process_learning_event.run(events[-1].pk)
        self.assertEqual(AdaptationDecision.objects.get(event=events[-1]).rule_code, "R0")
        self.session.refresh_from_db()
        self.assertEqual(self.session.current_difficulty, 3)

        self.session.topic = "scarce"
        self.session.current_difficulty = 2
        self.session.save(update_fields=["topic", "current_difficulty"])
        scarce = exercise("Scarce current level", topic="scarce", difficulty=2, hints=2)
        errors = [self.submit(scarce, "b") for _ in range(6)]
        process_learning_event.run(errors[-1].pk)
        self.assertEqual(AdaptationDecision.objects.get(event=errors[-1]).rule_code, "R3")
        self.session.refresh_from_db()
        self.assertEqual(self.session.current_difficulty, 2)

    def test_failed_head_is_visible_blocks_only_its_session_and_can_be_requeued(self):
        item = exercise("Current")
        first = self.submit(item, "b")
        second = self.submit(item, "b")
        unrelated_session = LearningSession.objects.create(user=self.user, topic=TOPIC)
        independent = submit_attempt(self.user, unrelated_session.pk, item.pk, "b", uuid4())[
            0
        ].event
        with patch("adaptation.services.RulePolicy.evaluate", side_effect=RuntimeError):
            for _ in range(3):
                LearningEvent.objects.filter(pk=first.pk).update(retry_at=None)
                process_learning_event.run(second.pk)
        first.refresh_from_db()
        self.assertEqual(first.status, EventStatus.FAILED)
        self.assertEqual(first.processing_failures, 3)
        self.assertEqual(
            set(
                recoverable_heads(timezone.now() + timedelta(seconds=11)).values_list(
                    "pk", flat=True
                )
            ),
            {independent.pk},
        )
        process_learning_event.run(independent.pk)
        self.assertTrue(AdaptationDecision.objects.filter(event=independent).exists())

        client = APIClient()
        client.force_authenticate(self.user)
        blocked = client.get(reverse("telemetry:event-detail", args=[second.pk])).data
        self.assertEqual(blocked["status"], EventStatus.PENDING)
        self.assertEqual(blocked["blocked_by_event_id"], str(first.pk))

        self.assertTrue(requeue_failed(first.pk))
        self.assertFalse(requeue_failed(first.pk))
        process_learning_event.run(second.pk)
        second.refresh_from_db()
        self.assertEqual(second.status, EventStatus.PROCESSED)


class PostgreSQLConcurrencyTests(TransactionTestCase):
    def setUp(self):
        self.user = student("concurrent")
        self.exercise = exercise("Exercise")
        self.first = LearningSession.objects.create(user=self.user, topic=TOPIC)
        self.second = LearningSession.objects.create(user=self.user, topic=TOPIC)

    def submit_together(self, submissions):
        barrier = Barrier(len(submissions), timeout=10)

        def post(data):
            close_old_connections()
            try:
                session_id, key = data
                client = APIClient()
                client.force_authenticate(self.user)
                barrier.wait()
                response = client.post(
                    reverse("learning:attempt-create"),
                    {
                        "session_id": str(session_id),
                        "exercise_id": str(self.exercise.pk),
                        "submission_key": str(key),
                        "answer": "a",
                    },
                    format="json",
                )
                return response.status_code, response.data
            finally:
                connections.close_all()

        with (
            patch("telemetry.dispatch.dispatch_event"),
            ThreadPoolExecutor(max_workers=2) as workers,
        ):
            return list(workers.map(post, submissions))

    def test_concurrent_replays_create_one_attempt_and_event(self):
        key = uuid4()
        results = self.submit_together([(self.first.pk, key), (self.first.pk, key)])
        self.assertEqual(sorted(code for code, _ in results), [200, 201])
        self.assertEqual(results[0][1], results[1][1])
        self.assertEqual(Attempt.objects.count(), 1)
        self.assertEqual(ExerciseProgress.objects.count(), 1)
        self.assertEqual(LearningEvent.objects.count(), 1)

    def test_concurrent_sessions_pay_the_same_exercise_only_once(self):
        results = self.submit_together([(self.first.pk, uuid4()), (self.second.pk, uuid4())])
        self.assertEqual([code for code, _ in results], [201, 201])
        self.assertEqual(sorted(data["xp_awarded"] for _, data in results), [0, 10])
        self.assertEqual(Attempt.objects.count(), 2)
        self.assertEqual(ExerciseProgress.objects.count(), 1)
        self.assertEqual(LearningEvent.objects.count(), 2)

    def test_concurrent_workers_commit_only_one_decision(self):
        with patch("telemetry.dispatch.dispatch_event"):
            attempt = submit_attempt(self.user, self.first.pk, self.exercise.pk, "b", uuid4())[0]
        event_id = attempt.event.pk
        barrier = Barrier(2, timeout=10)

        def process(_):
            close_old_connections()
            try:
                barrier.wait()
                return process_event(event_id).pk
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as workers:
            decisions = list(workers.map(process, range(2)))
        self.assertEqual(decisions[0], decisions[1])
        self.assertEqual(AdaptationDecision.objects.count(), 1)
