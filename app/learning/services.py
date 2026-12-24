from django.db import transaction
from django.shortcuts import get_object_or_404
from gamification.models import ExerciseProgress
from rest_framework.exceptions import APIException, ValidationError
from telemetry.models import EventKind, EventSource, LearningEvent

from .models import Attempt, AttemptOutcome, Exercise, ExerciseKind, LearningSession, SessionStatus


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


def _normalize(answer):
    # Preserve whitespace inside the answer, including indentation on later lines.
    return answer.replace("\r\n", "\n").replace("\r", "\n").strip()


def _is_correct(exercise, answer):
    if exercise.kind == ExerciseKind.CODE_QUIZ:
        if answer not in {option["id"] for option in exercise.options}:
            raise ValidationError({"answer": "Submit one of the listed option IDs."})
        return answer == exercise.answer_spec["correct_option"]

    return _normalize(answer) in {
        _normalize(value) for value in exercise.answer_spec["accepted_answers"]
    }


@transaction.atomic
def submit_attempt(user, session_id, exercise_id, answer, submission_key):
    session = get_locked_session(user, session_id)
    # A retry returns the committed result even if the session has since closed.
    existing = (
        Attempt.objects.select_related("event")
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

    if correct:
        feedback = exercise.explanation or "Correct. Well done!"
    elif exercise.kind == ExerciseKind.CODE_QUIZ:
        feedback = exercise.feedback_by_option.get(answer, "Check the code and try again.")
    else:
        feedback = "That form is not in the accepted answers. Check the fragment and its spacing."

    attempt = Attempt.objects.create(
        session=session,
        exercise=exercise,
        submission_key=submission_key,
        answer=answer,
        outcome=AttemptOutcome.CORRECT if correct else AttemptOutcome.INCORRECT,
        feedback=feedback,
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


def select_next_exercise(user_id, difficulty, topic, *, at=None, exclude_id=None, skill=None):
    completions = ExerciseProgress.objects.filter(user_id=user_id)
    exercises = Exercise.objects.filter(is_active=True, difficulty=difficulty)
    if topic:
        exercises = exercises.filter(topic=topic)
    if at is not None:
        # A delayed worker considers publications and completions through receipt time.
        completions = completions.filter(completed_at__lte=at)
        exercises = exercises.filter(published_at__lte=at)
    if exclude_id:
        exercises = exercises.exclude(pk=exclude_id)
    remaining = exercises.exclude(pk__in=completions.values("exercise_id"))
    if skill and (match := remaining.filter(skill=skill).first()):
        return match
    return remaining.first()
