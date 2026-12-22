import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.utils import timezone


class ExerciseKind(models.TextChoices):
    CODE_QUIZ = "CODE_QUIZ", "Code quiz"
    GUIDED_COMPLETION = "GUIDED_COMPLETION", "Guided completion"


class SessionStatus(models.TextChoices):
    ACTIVE = "ACTIVE", "Active"
    CLOSED = "CLOSED", "Closed"


DIFFICULTY_CHOICES = ((1, "1"), (2, "2"), (3, "3"))


def normalize_answer(answer):
    # Preserve whitespace inside the answer, including indentation on later lines.
    return answer.replace("\r\n", "\n").replace("\r", "\n").strip()


def difficulty_field(default=None):
    options = {} if default is None else {"default": default}
    return models.PositiveSmallIntegerField(choices=DIFFICULTY_CHOICES, **options)


class StudentProfile(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    initial_difficulty = difficulty_field(default=1)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(initial_difficulty__range=(1, 3)),
                name="student_initial_difficulty_1_to_3",
            )
        ]


class Exercise(models.Model):
    CONTENT_FIELDS = (
        "title",
        "topic",
        "kind",
        "difficulty",
        "prompt",
        "options",
        "answer_spec",
        "base_xp",
        "explanation",
    )

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    title = models.CharField(max_length=150)
    topic = models.SlugField(max_length=60)
    kind = models.CharField(max_length=20, choices=ExerciseKind)
    difficulty = difficulty_field()
    prompt = models.TextField()
    options = models.JSONField(default=list, blank=True)
    answer_spec = models.JSONField()
    base_xp = models.PositiveSmallIntegerField(default=10)
    explanation = models.TextField(blank=True, default="")
    is_active = models.BooleanField(default=False)
    published_at = models.DateTimeField(null=True, editable=False)

    class Meta:
        ordering = ["difficulty", "title", "id"]
        indexes = [models.Index(fields=["is_active", "topic", "difficulty"])]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(difficulty__range=(1, 3)), name="exercise_difficulty_1_to_3"
            ),
            models.CheckConstraint(
                condition=models.Q(is_active=False) | models.Q(published_at__isnull=False),
                name="active_exercise_is_published",
            ),
        ]

    def __str__(self):
        return self.title

    def clean(self):
        super().clean()
        if not isinstance(self.answer_spec, dict):
            raise ValidationError({"answer_spec": "Use a JSON object."})
        spec_keys = set(self.answer_spec) - {"feedback"}
        if self.kind == ExerciseKind.CODE_QUIZ:
            if not isinstance(self.options, list) or not 2 <= len(self.options) <= 10:
                raise ValidationError(
                    {"options": "Provide 2 to 10 options with identifiers and text."}
                )
            identifiers = set()
            for option in self.options:
                if (
                    not isinstance(option, dict)
                    or set(option) != {"id", "text"}
                    or not isinstance(option["id"], str)
                    or not 0 < len(option["id"].strip()) <= 60
                    or option["id"] != option["id"].strip()
                    or not isinstance(option["text"], str)
                    or not 0 < len(option["text"].strip()) <= 500
                    or option["id"] in identifiers
                ):
                    raise ValidationError({"options": "Each option needs a unique id and text."})
                identifiers.add(option["id"])
            correct = self.answer_spec.get("correct_option")
            if (
                spec_keys != {"correct_option"}
                or not isinstance(correct, str)
                or correct not in identifiers
            ):
                raise ValidationError({"answer_spec": "Set correct_option to a listed option id."})
        elif self.kind == ExerciseKind.GUIDED_COMPLETION:
            accepted = self.answer_spec.get("accepted_answers")
            if self.options != []:
                raise ValidationError({"options": "Leave options empty for a guided completion."})
            if (
                spec_keys != {"accepted_answers"}
                or not isinstance(accepted, list)
                or not 1 <= len(accepted) <= 20
                or any(
                    not isinstance(answer, str) or not answer.strip() or len(answer) > 4000
                    for answer in accepted
                )
            ):
                raise ValidationError({"answer_spec": "Provide 1 to 20 accepted answer strings."})
        # Only a known kind has had its spec validated above.
        if "feedback" in self.answer_spec and self.kind in ExerciseKind.values:
            self._clean_feedback(self.answer_spec["feedback"])

    def _clean_feedback(self, feedback):
        limit = Attempt._meta.get_field("feedback").max_length
        if not isinstance(feedback, dict) or any(
            not isinstance(message, str) or not message.strip() or len(message) > limit
            for message in feedback.values()
        ):
            raise ValidationError(
                {"answer_spec": f"Feedback maps wrong answers to 1 to {limit} characters."}
            )
        if self.kind == ExerciseKind.CODE_QUIZ:
            wrong = {option["id"] for option in self.options}
            wrong.discard(self.answer_spec["correct_option"])
            if not set(feedback) <= wrong:
                raise ValidationError({"answer_spec": "Key quiz feedback by wrong option ids."})
        else:
            keys = {normalize_answer(key) for key in feedback}
            accepted = {normalize_answer(a) for a in self.answer_spec["accepted_answers"]}
            if "" in keys or len(keys) != len(feedback) or keys & accepted:
                raise ValidationError(
                    {"answer_spec": "Key feedback by distinct, nonblank wrong answers."}
                )

    @transaction.atomic
    def save(self, *args, **kwargs):
        # Keep published content stable for existing attempts and XP, even after archival.
        previous = Exercise.objects.select_for_update().filter(pk=self.pk).first()
        if previous is not None and previous.published_at:
            self.published_at = previous.published_at
            if any(
                getattr(self, field) != getattr(previous, field) for field in self.CONTENT_FIELDS
            ):
                raise ValidationError("Create a new exercise version to change published content.")
        elif self.is_active:
            self.full_clean(exclude={"published_at"}, validate_constraints=False)
            self.published_at = timezone.now()
            if kwargs.get("update_fields") is not None:
                kwargs["update_fields"] = {*kwargs["update_fields"], "published_at"}
        super().save(*args, **kwargs)


class Hint(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    exercise = models.ForeignKey(Exercise, on_delete=models.PROTECT, related_name="hints")
    order = models.PositiveSmallIntegerField()
    content = models.TextField()

    class Meta:
        ordering = ["order"]
        constraints = [
            models.UniqueConstraint(fields=["exercise", "order"], name="unique_hint_order"),
            models.CheckConstraint(condition=models.Q(order__gte=1), name="hint_order_positive"),
        ]

    def __str__(self):
        return f"{self.exercise} #{self.order}"

    @transaction.atomic
    def save(self, *args, **kwargs):
        previous = Hint.objects.filter(pk=self.pk).values_list("exercise_id", flat=True).first()
        # Share the publication lock on both exercise rows when moving a hint.
        exercises = list(
            Exercise.objects.select_for_update()
            .filter(pk__in={self.exercise_id, previous})
            .order_by("pk")
        )
        if any(exercise.published_at is not None for exercise in exercises):
            raise ValidationError("Hints can only be edited while their exercise is a draft.")
        super().save(*args, **kwargs)

    @transaction.atomic
    def delete(self, *args, **kwargs):
        exercise = Exercise.objects.select_for_update().get(pk=self.exercise_id)
        if exercise.published_at:
            raise ValidationError("Hints can only be deleted while their exercise is a draft.")
        return super().delete(*args, **kwargs)


class LearningSession(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    topic = models.SlugField(max_length=60, blank=True)
    status = models.CharField(max_length=10, choices=SessionStatus, default=SessionStatus.ACTIVE)
    current_difficulty = difficulty_field(default=1)
    last_event_sequence = models.PositiveIntegerField(default=0)
    started_at = models.DateTimeField(auto_now_add=True)
    ended_at = models.DateTimeField(null=True)

    class Meta:
        ordering = ["-started_at", "id"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(current_difficulty__range=(1, 3)),
                name="session_difficulty_1_to_3",
            ),
            models.CheckConstraint(
                condition=models.Q(status=SessionStatus.ACTIVE, ended_at__isnull=True)
                | models.Q(status=SessionStatus.CLOSED, ended_at__isnull=False),
                name="session_status_matches_end",
            ),
        ]


class AttemptOutcome(models.TextChoices):
    CORRECT = "CORRECT", "Correct"
    INCORRECT = "INCORRECT", "Incorrect"


class Attempt(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    session = models.ForeignKey(LearningSession, on_delete=models.CASCADE, related_name="attempts")
    exercise = models.ForeignKey(Exercise, on_delete=models.PROTECT)
    submission_key = models.UUIDField()
    answer = models.TextField()
    outcome = models.CharField(max_length=10, choices=AttemptOutcome)
    feedback = models.CharField(max_length=200)
    first_completion = models.BooleanField(default=False)
    xp_awarded = models.PositiveSmallIntegerField(default=0)
    received_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["session", "submission_key"], name="unique_submission_key"
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(first_completion=True, outcome=AttemptOutcome.CORRECT)
                    | models.Q(first_completion=False, xp_awarded=0)
                ),
                name="xp_requires_first_correct_completion",
            ),
        ]
