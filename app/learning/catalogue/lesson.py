"""Authored Python lessons. Only the management command imports this catalogue."""

from dataclasses import dataclass

from learning.models import ExerciseKind


@dataclass(frozen=True, kw_only=True)
class Lesson:
    key: str
    title: str
    level: int
    skill: str
    code: str
    hints: tuple[str, str]
    explanation: str

    def fields(self):
        return dict(
            title=self.title,
            difficulty=self.level,
            skill=self.skill,
            code_snippet=self.code,
            explanation=self.explanation,
            base_xp=10 * self.level,
        )


@dataclass(frozen=True, kw_only=True)
class Quiz(Lesson):
    # Keep each distractor next to its feedback. Only the right choice has no correction.
    choices: tuple[tuple[str, str | None], ...]

    def fields(self):
        options, feedback, correct = [], {}, []
        for key, (text, correction) in zip("abc", self.choices, strict=True):
            options.append({"id": key, "text": text})
            if correction is None:
                correct.append(key)
            else:
                feedback[key] = correction
        (answer,) = correct
        return dict(
            **super().fields(),
            kind=ExerciseKind.CODE_QUIZ,
            prompt="What does this print?",
            options=options,
            answer_spec={"correct_option": answer},
            feedback_by_option=feedback,
        )


@dataclass(frozen=True, kw_only=True)
class Completion(Lesson):
    task: str
    answers: tuple[str, ...]
    output: str

    def fields(self):
        return dict(
            **super().fields(),
            kind=ExerciseKind.GUIDED_COMPLETION,
            prompt=f"{self.task}\nExpected output: {self.output}",
            options=[],
            answer_spec={"accepted_answers": list(self.answers)},
        )
