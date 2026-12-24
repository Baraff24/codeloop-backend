import logging
from datetime import timedelta

from django.db import transaction
from django.db.models import Exists, OuterRef, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from learning.models import Hint, LearningSession, SessionStatus
from learning.services import (
    LearningConflict,
    get_locked_session,
    require_active,
    select_next_exercise,
)
from telemetry.dispatch import dispatch_after_commit
from telemetry.models import EventKind, EventStatus, LearningEvent

from .models import DIFFICULTY_CHANGES, AdaptationAction, AdaptationDecision, ResponseStatus
from .policy import DIFFICULTY_COOLDOWN, POLICY_VERSION, AdaptationContext, RulePolicy

logger = logging.getLogger(__name__)
MAX_PROCESSING_FAILURES = 3
RECOVERY_AGE = timedelta(seconds=10)


def session_backlog():
    return LearningEvent.objects.exclude(status=EventStatus.PROCESSED)


def recoverable_heads(now):
    # An earlier pending or failed event keeps later events out of the recovery batch.
    earlier = session_backlog().filter(
        session_id=OuterRef("session_id"), sequence_number__lt=OuterRef("sequence_number")
    )
    return (
        LearningEvent.objects.filter(
            status=EventStatus.PENDING, received_at__lte=now - RECOVERY_AGE
        )
        .filter(Q(retry_at__isnull=True) | Q(retry_at__lte=now))
        .filter(~Exists(earlier))
        .order_by("received_at", "id")
    )


def build_context(event, session):
    # Attempts can arrive while a task waits in Redis. Use only evidence up to this event.
    history = LearningEvent.objects.filter(
        session=session, sequence_number__lte=event.sequence_number
    )
    decisions = AdaptationDecision.objects.filter(event__in=history)
    difficulty = session.current_difficulty
    change_sequence, change_time = session.last_choice_sequence, session.last_choice_at
    can_propose = session.status == SessionStatus.ACTIVE and not pending_choices(session).exists()
    # Use server receipt times so worker delays cannot shorten the cooldown.
    cooldown_elapsed = change_time is None or event.received_at - change_time >= DIFFICULTY_COOLDOWN
    hint = lower_exercise = higher_exercise = None
    errors_since_change = errors_since_hint = completions = 0

    if event.kind in (EventKind.HINT_REQUESTED, EventKind.ATTEMPT_INCORRECT):
        exercise_events = history.filter(exercise_id=event.exercise_id)
        shown_hints = decisions.filter(
            event__exercise_id=event.exercise_id, action=AdaptationAction.SHOW_HINT
        )
        hint = (
            Hint.objects.filter(exercise_id=event.exercise_id)
            .exclude(pk__in=shown_hints.values("hint_id"))
            .first()
        )

    if event.kind == EventKind.ATTEMPT_INCORRECT:
        last_correct = (
            exercise_events.filter(kind=EventKind.ATTEMPT_CORRECT)
            .order_by("-sequence_number")
            .values_list("sequence_number", flat=True)
            .first()
            or 0
        )
        last_hint = (
            shown_hints.order_by("-event__sequence_number")
            .values_list("event__sequence_number", flat=True)
            .first()
            or 0
        )
        # A hint resets the hint counter. The difficulty counter keeps the earlier errors.
        errors = exercise_events.filter(kind=EventKind.ATTEMPT_INCORRECT)
        errors_since_change = errors.filter(
            sequence_number__gt=max(last_correct, change_sequence)
        ).count()
        errors_since_hint = errors.filter(sequence_number__gt=max(last_correct, last_hint)).count()
        if (
            can_propose
            and event.exercise.difficulty == difficulty
            and difficulty > 1
            and errors_since_change >= 6
            and cooldown_elapsed
        ):
            lower_exercise = select_next_exercise(
                session.user_id,
                difficulty - 1,
                session.topic,
                at=event.received_at,
                skill=event.exercise.skill,
            )

    if (
        event.kind == EventKind.ATTEMPT_CORRECT
        and event.exercise.difficulty == difficulty
        and event.attempt.first_completion
    ):
        previous_for_exercise = history.filter(
            exercise_id=OuterRef("exercise_id"), sequence_number__lt=OuterRef("sequence_number")
        )
        clean_completions = history.filter(
            sequence_number__gt=change_sequence,
            kind=EventKind.ATTEMPT_CORRECT,
            exercise__difficulty=difficulty,
            attempt__first_completion=True,
        ).filter(
            ~Exists(
                previous_for_exercise.filter(
                    kind__in=[
                        EventKind.ATTEMPT_INCORRECT,
                        EventKind.ATTEMPT_CORRECT,
                    ]
                )
            ),
            ~Exists(previous_for_exercise.filter(decision__action=AdaptationAction.SHOW_HINT)),
        )
        # R4 needs the current event to be a first-try completion as well.
        if clean_completions.filter(pk=event.pk).exists():
            completions = clean_completions.values("exercise_id").distinct().count()
        if can_propose and difficulty < 3 and completions >= 3 and cooldown_elapsed:
            higher_exercise = select_next_exercise(
                session.user_id,
                difficulty + 1,
                session.topic,
                at=event.received_at,
                skill=event.exercise.skill,
            )

    return AdaptationContext(
        kind=event.kind,
        difficulty=difficulty,
        cooldown_elapsed=cooldown_elapsed,
        errors_since_difficulty_change=errors_since_change,
        errors_since_hint=errors_since_hint,
        first_try_completions=completions,
        next_hint_id=hint.pk if hint else None,
        lower_exercise_id=lower_exercise.pk if lower_exercise else None,
        higher_exercise_id=higher_exercise.pk if higher_exercise else None,
    )


@transaction.atomic
def process_event(event_id):
    session_id = (
        LearningEvent.objects.filter(pk=event_id).values_list("session_id", flat=True).first()
    )
    if session_id is None:
        return None
    session = LearningSession.objects.select_for_update().filter(pk=session_id).first()
    if session is None:
        return None
    event = LearningEvent.objects.select_related("exercise").get(pk=event_id)
    if event.status == EventStatus.PROCESSED:
        return event.decision
    if event.status == EventStatus.FAILED or (event.retry_at and event.retry_at > timezone.now()):
        return None
    if (
        session_backlog()
        .filter(session=session, sequence_number__lt=event.sequence_number)
        .exists()
    ):
        return None

    # Roll back a partial decision while retaining the lock to record the failed attempt.
    try:
        with transaction.atomic():
            context = build_context(event, session)
            plan = RulePolicy.evaluate(context)
            decision = AdaptationDecision.objects.create(
                event=event,
                action=plan.action,
                rule_code=plan.rule_code,
                policy_version=POLICY_VERSION,
                reason=plan.reason,
                reason_code=plan.reason_code,
                response_status=ResponseStatus.PENDING
                if plan.action in DIFFICULTY_CHANGES
                else ResponseStatus.NOT_REQUIRED,
                evidence={
                    "sequence_number": event.sequence_number,
                    "errors_since_difficulty_change": context.errors_since_difficulty_change,
                    "errors_since_hint": context.errors_since_hint,
                    "first_try_completions": context.first_try_completions,
                    "cooldown_elapsed": context.cooldown_elapsed,
                },
                previous_difficulty=context.difficulty,
                new_difficulty=plan.new_difficulty,
                hint_id=plan.hint_id,
                next_exercise_id=plan.next_exercise_id,
            )
            event.status = EventStatus.PROCESSED
            event.processed_at = timezone.now()
            event.retry_at = None
            event.save(update_fields=["status", "processed_at", "retry_at"])
    except Exception as error:
        event.processing_failures += 1
        event.processed_at = None
        if event.processing_failures >= MAX_PROCESSING_FAILURES:
            event.status = EventStatus.FAILED
            event.retry_at = None
        else:
            event.status = EventStatus.PENDING
            event.retry_at = timezone.now() + timedelta(seconds=2**event.processing_failures)
        event.save(update_fields=["processing_failures", "status", "retry_at", "processed_at"])
        logger.warning(
            "learning_event_processing_error session_id=%s event_id=%s status=%s failures=%s error=%s",
            session_id,
            event_id,
            event.status,
            event.processing_failures,
            type(error).__name__,
        )
        return None

    transaction.on_commit(
        lambda: logger.info(
            "learning_event_processed session_id=%s event_id=%s rule=%s latency_ms=%.0f",
            session_id,
            event_id,
            plan.rule_code,
            (event.processed_at - event.received_at).total_seconds() * 1000,
        )
    )
    return decision


@transaction.atomic
def requeue_failed(event_id):
    session_id = (
        LearningEvent.objects.filter(pk=event_id, status=EventStatus.FAILED)
        .values_list("session_id", flat=True)
        .first()
    )
    if session_id is None:
        return False
    session = LearningSession.objects.select_for_update().filter(pk=session_id).first()
    if session is None:
        return False
    event = LearningEvent.objects.filter(pk=event_id, status=EventStatus.FAILED).first()
    if event is None:
        return False
    event.status = EventStatus.PENDING
    event.processing_failures = 0
    event.retry_at = None
    event.save(update_fields=["status", "processing_failures", "retry_at"])
    dispatch_after_commit(event.pk)
    return True


def pending_choices(session):
    return AdaptationDecision.objects.filter(
        event__session=session, response_status=ResponseStatus.PENDING
    )


def _record_choice(session, target):
    session.current_difficulty = target
    session.last_choice_at = timezone.now()
    session.last_choice_sequence = session.last_event_sequence
    session.save(update_fields=["current_difficulty", "last_choice_at", "last_choice_sequence"])


def _require_caught_up(session):
    require_active(session)
    if session_backlog().filter(session=session).exists():
        raise LearningConflict(
            {"code": "EVENTS_PENDING", "detail": "The tutor is catching up. Try again shortly."}
        )


@transaction.atomic
def respond_to_decision(user, pk, choice):
    # All writers take the session lock first, including the worker and session close.
    owned = AdaptationDecision.objects.filter(
        event__session__user=user, action__in=DIFFICULTY_CHANGES
    )
    reference = get_object_or_404(owned.values("event__session_id"), pk=pk)
    session = get_locked_session(user, reference["event__session_id"])
    decision = owned.select_related("event__exercise").get(pk=pk)
    status = ResponseStatus.ACCEPTED if choice == "ACCEPT" else ResponseStatus.DECLINED
    if decision.response_status == status:
        return session
    if decision.response_status != ResponseStatus.PENDING:
        raise LearningConflict("This suggestion has already been resolved. Refresh the session.")
    _require_caught_up(session)
    if status == ResponseStatus.ACCEPTED:
        candidate = select_next_exercise(
            user.pk, decision.new_difficulty, session.topic, skill=decision.event.exercise.skill
        )
        if candidate is None or session.current_difficulty != decision.previous_difficulty:
            decision.response_status = ResponseStatus.EXPIRED
            decision.save(update_fields=["response_status"])
            return session
        decision.next_exercise = candidate
    _record_choice(
        session,
        decision.new_difficulty
        if status == ResponseStatus.ACCEPTED
        else session.current_difficulty,
    )
    decision.response_status = status
    decision.responded_at = session.last_choice_at
    decision.responded_after_sequence = session.last_event_sequence
    decision.save(
        update_fields=[
            "response_status",
            "responded_at",
            "responded_after_sequence",
            "next_exercise",
        ]
    )
    return session


@transaction.atomic
def choose_available_level(user, session_id, target):
    """Explicit continuation when the learner ran out of unfinished exercises."""
    session = get_locked_session(user, session_id)
    require_active(session)
    if session.current_difficulty == target:
        return session
    _require_caught_up(session)
    if pending_choices(session).exists():
        raise LearningConflict("Resolve the current level suggestion first.")
    if select_next_exercise(user.pk, session.current_difficulty, session.topic):
        raise LearningConflict("There are still exercises at your current level.")
    if not select_next_exercise(user.pk, target, session.topic):
        raise LearningConflict("This level has no unfinished exercises.")
    _record_choice(session, target)
    return session
