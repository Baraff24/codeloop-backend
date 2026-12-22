from django.db import transaction
from django.shortcuts import get_object_or_404
from gamification.models import ExerciseProgress
from rest_framework.exceptions import APIException, ValidationError
from telemetry.models import EventKind, EventSource, LearningEvent

from .models import (
    Attempt,
    AttemptOutcome,
    Exercise,
    ExerciseKind,
    LearningSession,
    SessionStatus,
    normalize_answer,
)


class LearningConflict(APIException):
    status_code = 409
    default_code = "conflict"


def get_locked_session(user, session_id):
    return get_object_or_404(LearningSession.objects.select_for_update(), pk=session_id, user=user)


def require_active(session):
    if session.status != SessionStatus.ACTIVE:
        raise LearningConflict("The session is closed.")


def get_active_exercise(session, exercise_id):
    exercises = Exercise.objects.filter(is_active=True)
    if session.topic:
        exercises = exercises.filter(topic=session.topic)
    return get_object_or_404(exercises, pk=exercise_id)


def _is_correct(exercise, answer):
    if exercise.kind == ExerciseKind.CODE_QUIZ:
        if answer not in {option["id"] for option in exercise.options}:
            raise ValidationError({"answer": "Submit one of the listed option IDs."})
        return answer == exercise.answer_spec["correct_option"]

    return normalize_answer(answer) in {
        normalize_answer(value) for value in exercise.answer_spec["accepted_answers"]
    }


def _feedback(exercise, answer, correct):
    if correct:
        return "Correct. Well done!"
    messages = {
        normalize_answer(key): message
        for key, message in exercise.answer_spec.get("feedback", {}).items()
    }
    return messages.get(normalize_answer(answer), "That answer does not match. Try again.")


@transaction.atomic
def submit_attempt(user, session_id, exercise_id, answer, submission_key):
    session = get_locked_session(user, session_id)
    # A retry returns the committed result even if the session has since closed.
    existing = (
        Attempt.objects.select_related("event", "exercise")
        .filter(session=session, submission_key=submission_key)
        .first()
    )
    if existing is not None:
        if (existing.exercise_id, existing.answer) != (exercise_id, answer):
            raise LearningConflict("This submission key was already used with different input.")
        return existing, False

    require_active(session)
    exercise = get_active_exercise(session, exercise_id)
    correct = _is_correct(exercise, answer)
    first_completion = False
    xp_awarded = 0
    if correct:
        # The unique constraint covers concurrent submissions in different sessions.
        progress, first_completion = ExerciseProgress.objects.get_or_create(
            user=user, exercise=exercise, defaults={"xp_awarded": exercise.base_xp}
        )
        if first_completion:
            xp_awarded = progress.xp_awarded

    attempt = Attempt.objects.create(
        session=session,
        exercise=exercise,
        submission_key=submission_key,
        answer=answer,
        outcome=AttemptOutcome.CORRECT if correct else AttemptOutcome.INCORRECT,
        feedback=_feedback(exercise, answer, correct),
        first_completion=first_completion,
        xp_awarded=xp_awarded,
    )
    # The attempt, XP and event commit together. The publisher runs after commit.
    LearningEvent.record(
        session=session,
        exercise_id=exercise_id,
        event_key=submission_key,
        kind=EventKind.ATTEMPT_CORRECT if correct else EventKind.ATTEMPT_INCORRECT,
        source=EventSource.SERVER,
        attempt=attempt,
    )
    return attempt, True


def select_next_exercise(user_id, difficulty, topic, *, at=None):
    completions = ExerciseProgress.objects.filter(user_id=user_id)
    exercises = Exercise.objects.filter(is_active=True, difficulty=difficulty)
    if topic:
        exercises = exercises.filter(topic=topic)
    if at is not None:
        # A delayed worker considers publications and completions through receipt time.
        completions = completions.filter(completed_at__lte=at)
        exercises = exercises.filter(published_at__lte=at)
    return exercises.exclude(pk__in=completions.values("exercise_id")).first()
