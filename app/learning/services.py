from dataclasses import dataclass

from django.db import transaction
from gamification.models import ExerciseProgress
from gamification.services import RewardService
from telemetry.services import EventService

from .models import Attempt, AttemptOutcome, Exercise, ExerciseKind
from .sessions import (
    InvalidAnswer,
    LearningConflict,
    get_active_exercise,
    get_locked_session,
    require_active,
)


@dataclass(frozen=True)
class EvaluationResult:
    outcome: str
    feedback: str


class AnswerEvaluator:
    @staticmethod
    def evaluate(exercise, answer):
        if exercise.kind == ExerciseKind.CODE_QUIZ:
            if answer not in {option["id"] for option in exercise.options}:
                raise InvalidAnswer("Submit one of the listed option IDs.")
            correct = answer == exercise.answer_spec["correct_option"]
        else:
            accepted = {
                AnswerEvaluator._normalize(value)
                for value in exercise.answer_spec["accepted_answers"]
            }
            correct = AnswerEvaluator._normalize(answer) in accepted

        if correct:
            return EvaluationResult(AttemptOutcome.CORRECT, "Correct. Well done!")
        return EvaluationResult(AttemptOutcome.INCORRECT, "That answer does not match. Try again.")

    @staticmethod
    def _normalize(answer):
        # Preserve whitespace inside the answer, including indentation on later lines.
        return answer.replace("\r\n", "\n").replace("\r", "\n").strip()


class AttemptService:
    @staticmethod
    @transaction.atomic
    def submit(user, session_id, exercise_id, answer, submission_key):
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
        result = AnswerEvaluator.evaluate(exercise, answer)
        first_completion = False
        xp_awarded = 0
        if result.outcome == AttemptOutcome.CORRECT:
            progress, first_completion = RewardService.award_first_completion(user, exercise)
            if first_completion:
                xp_awarded = progress.xp_awarded
        attempt = Attempt.objects.create(
            session=session,
            exercise=exercise,
            submission_key=submission_key,
            answer=answer,
            outcome=result.outcome,
            feedback=result.feedback,
            first_completion=first_completion,
            xp_awarded=xp_awarded,
        )
        # The attempt, XP and event commit together. The publisher runs after commit.
        EventService.record_server_event(attempt)
        return attempt, True


class ExerciseSelector:
    @staticmethod
    def select_next(user_id, difficulty, topic, *, at=None):
        # For a delayed event, count publications and completions through its receipt time.
        completions = ExerciseProgress.objects.filter(user_id=user_id)
        if at is not None:
            completions = completions.filter(completed_at__lte=at)
        exercises = Exercise.objects.filter(is_active=True, difficulty=difficulty)
        if topic:
            exercises = exercises.filter(topic=topic)
        if at is not None:
            exercises = exercises.filter(published_at__lte=at)
        return exercises.exclude(pk__in=completions.values("exercise_id")).first()
