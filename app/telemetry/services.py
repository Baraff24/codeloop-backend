from django.db import transaction
from learning.models import AttemptOutcome
from learning.sessions import (
    LearningConflict,
    get_active_exercise,
    get_locked_session,
    require_active,
)

from .dispatch import dispatch_after_commit
from .models import EventKind, EventSource, LearningEvent


class EventService:
    @staticmethod
    def _record(session, exercise_id, event_key, kind, source, payload, attempt=None):
        # The caller holds the session lock until both the counter and event are committed.
        session.last_event_sequence += 1
        session.save(update_fields=["last_event_sequence"])
        event = LearningEvent.objects.create(
            session=session,
            exercise_id=exercise_id,
            attempt=attempt,
            event_key=event_key,
            kind=kind,
            source=source,
            payload=payload,
            sequence_number=session.last_event_sequence,
        )
        dispatch_after_commit(event.pk)
        return event

    @classmethod
    def record_server_event(cls, attempt):
        kind = (
            EventKind.ATTEMPT_CORRECT
            if attempt.outcome == AttemptOutcome.CORRECT
            else EventKind.ATTEMPT_INCORRECT
        )
        return cls._record(
            attempt.session,
            attempt.exercise_id,
            attempt.submission_key,
            kind,
            EventSource.SERVER,
            {},
            attempt=attempt,
        )

    @classmethod
    @transaction.atomic
    def record_client_event(cls, user, data):
        session = get_locked_session(user, data["session_id"])
        exercise_id = data["exercise_id"]
        event_key = data["event_key"]
        kind = data["kind"]
        payload = data["payload"]
        # The event source gives client request keys their own namespace.
        existing = LearningEvent.objects.filter(
            session=session, source=EventSource.CLIENT, event_key=event_key
        ).first()
        if existing is not None:
            if (existing.exercise_id, existing.kind, existing.payload) != (
                exercise_id,
                kind,
                payload,
            ):
                raise LearningConflict("This event key was already used with different input.")
            return existing, False

        require_active(session)
        get_active_exercise(session, exercise_id)
        return cls._record(session, exercise_id, event_key, kind, EventSource.CLIENT, payload), True
