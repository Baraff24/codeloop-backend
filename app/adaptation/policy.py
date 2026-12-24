from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID

from telemetry.models import EventKind

from .models import AdaptationAction

POLICY_VERSION = "2.0"
DIFFICULTY_COOLDOWN = timedelta(seconds=120)


@dataclass(frozen=True)
class AdaptationContext:
    kind: str
    difficulty: int
    cooldown_elapsed: bool
    errors_since_difficulty_change: int
    errors_since_hint: int
    first_try_completions: int
    next_hint_id: UUID | None
    lower_exercise_id: UUID | None
    higher_exercise_id: UUID | None


@dataclass(frozen=True)
class ProposedDecision:
    action: str
    rule_code: str
    reason: str
    new_difficulty: int
    hint_id: UUID | None = None
    next_exercise_id: UUID | None = None
    reason_code: str = "INSUFFICIENT_EVIDENCE"


class RulePolicy:
    @staticmethod
    def evaluate(context):
        difficulty = context.difficulty
        if context.kind == EventKind.HINT_REQUESTED:
            if context.next_hint_id:
                return ProposedDecision(
                    AdaptationAction.SHOW_HINT,
                    "R1",
                    "Here is the next available hint.",
                    difficulty,
                    hint_id=context.next_hint_id,
                    reason_code="HINT_REQUESTED",
                )
            return ProposedDecision(
                AdaptationAction.NO_CHANGE,
                "R0",
                "No more hints are available.",
                difficulty,
                reason_code="NO_HINTS_REMAINING",
            )

        if context.kind == EventKind.ATTEMPT_INCORRECT:
            if context.errors_since_difficulty_change >= 6 and context.lower_exercise_id:
                return ProposedDecision(
                    AdaptationAction.LOWER_DIFFICULTY,
                    "R2",
                    "Six misses on this exercise. A simpler problem could help you practise the concept.",
                    difficulty - 1,
                    next_exercise_id=context.lower_exercise_id,
                    reason_code="REPEATED_ERRORS",
                )
            if context.errors_since_hint == 3 and context.next_hint_id:
                return ProposedDecision(
                    AdaptationAction.OFFER_HINT,
                    "R3",
                    "After three attempts you can reveal a clue or keep working independently.",
                    difficulty,
                    reason_code="HINT_AVAILABLE",
                )
        elif context.first_try_completions >= 3 and context.higher_exercise_id:
            return ProposedDecision(
                AdaptationAction.RAISE_DIFFICULTY,
                "R4",
                "You solved three different exercises on your first try without hints.",
                difficulty + 1,
                next_exercise_id=context.higher_exercise_id,
                reason_code="CLEAN_COMPLETIONS",
            )

        if context.first_try_completions >= 3 or context.errors_since_difficulty_change >= 6:
            if not context.cooldown_elapsed:
                return ProposedDecision(
                    AdaptationAction.NO_CHANGE,
                    "R0",
                    "Level change on cooldown.",
                    difficulty,
                    reason_code="COOLDOWN_ACTIVE",
                )
            return ProposedDecision(
                AdaptationAction.NO_CHANGE,
                "R0",
                "No compatible level change available.",
                difficulty,
                reason_code="NO_COMPATIBLE_EXERCISE",
            )

        return ProposedDecision(
            AdaptationAction.NO_CHANGE,
            "R0",
            "No adaptive support is available for this result.",
            difficulty,
        )
