from django.db import transaction
from django.utils import timezone

from .models import Exercise, LearningSession, SessionStatus, StudentProfile


class ResourceNotFound(Exception):
    pass


class LearningConflict(Exception):
    pass


class InvalidAnswer(Exception):
    pass


def get_locked_session(user, session_id):
    try:
        return LearningSession.objects.select_for_update().get(pk=session_id, user=user)
    except LearningSession.DoesNotExist as error:
        raise ResourceNotFound("Learning session not found.") from error


def require_active(session):
    if session.status != SessionStatus.ACTIVE:
        raise LearningConflict("The session is closed.")


def get_active_exercise(session, exercise_id):
    exercises = Exercise.objects.filter(is_active=True)
    if session.topic:
        exercises = exercises.filter(topic=session.topic)
    try:
        return exercises.get(pk=exercise_id)
    except Exercise.DoesNotExist as error:
        raise ResourceNotFound("Exercise not found for this session.") from error


@transaction.atomic
def open_session(user, topic):
    profile, _ = StudentProfile.objects.get_or_create(user=user)
    return LearningSession.objects.create(
        user=user, topic=topic, current_difficulty=profile.initial_difficulty
    )


@transaction.atomic
def close_session(user, session_id):
    session = get_locked_session(user, session_id)
    if session.status == SessionStatus.ACTIVE:
        session.status = SessionStatus.CLOSED
        session.ended_at = timezone.now()
        session.save(update_fields=["status", "ended_at"])
    return session
