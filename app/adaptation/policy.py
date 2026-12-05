from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID

from telemetry.models import EventKind

from .models import AdaptationAction

POLICY_VERSION = "1.0"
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
                )
            return ProposedDecision(
                AdaptationAction.NO_CHANGE, "R0", "No more hints are available.", difficulty
            )

        if context.kind == EventKind.ATTEMPT_INCORRECT:
            if context.errors_since_difficulty_change >= 6 and context.lower_exercise_id:
                return ProposedDecision(
                    AdaptationAction.LOWER_DIFFICULTY,
                    "R2",
                    "Six consecutive incorrect answers. The next exercise will be one level easier.",
                    difficulty - 1,
                    next_exercise_id=context.lower_exercise_id,
                )
            if context.errors_since_hint >= 3 and context.next_hint_id:
                return ProposedDecision(
                    AdaptationAction.SHOW_HINT,
                    "R3",
                    "Three consecutive incorrect answers. Here is a hint.",
                    difficulty,
                    hint_id=context.next_hint_id,
                )
        elif context.first_try_completions >= 3 and context.higher_exercise_id:
            return ProposedDecision(
                AdaptationAction.RAISE_DIFFICULTY,
                "R4",
                "Three exercises solved on the first try without hints. The next one will be harder.",
                difficulty + 1,
                next_exercise_id=context.higher_exercise_id,
            )

        return ProposedDecision(
            AdaptationAction.NO_CHANGE,
            "R0",
            "No adaptive support is available for this result.",
            difficulty,
        )
