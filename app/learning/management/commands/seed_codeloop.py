import os
from uuid import NAMESPACE_URL, uuid5

from allauth.account.models import EmailAddress
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError, transaction

from learning.catalogue import TOPICS
from learning.content_v1 import teaching_fields
from learning.models import Exercise, ExerciseKind, Hint

TOPIC = "python-basics"
DEMO_USERNAME = "codeloop-demo"
DEMO_EMAIL = "demo@codeloop.example"


def quiz(key, title, difficulty, prompt, choices, correct, hints):
    return (
        key,
        title,
        difficulty,
        prompt,
        ExerciseKind.CODE_QUIZ,
        [{"id": option_id, "text": text} for option_id, text in choices],
        {"correct_option": correct},
        hints,
    )


def completion(key, title, difficulty, prompt, accepted, hints):
    return (
        key,
        title,
        difficulty,
        prompt,
        ExerciseKind.GUIDED_COMPLETION,
        [],
        {"accepted_answers": accepted},
        hints,
    )


ORIGINAL_EXERCISES = (
    quiz(
        "arithmetic",
        "01. Arithmetic order",
        1,
        "What does this print?\n\nprint(2 + 3 * 4)",
        (("a", "20"), ("b", "14"), ("c", "24")),
        "b",
        ("Multiplication runs before addition.", "First find the value of 3 times 4."),
    ),
    quiz(
        "length",
        "02. List length",
        1,
        'What does this print?\n\nprint(len(["a", "b", "c"]))',
        (("a", "2"), ("b", "4"), ("c", "3")),
        "c",
        ("Count the elements between the brackets.", "Each quoted string counts as one element."),
    ),
    completion(
        "print",
        "03. Print a variable",
        1,
        "Fill the blank with the variable name to print the value 7.\n\nx = 7\nprint(___)",
        ["x"],
        (
            "Use the name on the left of the assignment.",
            "Do not surround the variable with quotes.",
        ),
    ),
    quiz(
        "range",
        "04. Loop boundaries",
        2,
        "What does this print?\n\nprint(list(range(1, 4)))",
        (("a", "[1, 2, 3]"), ("b", "[1, 2, 3, 4]"), ("c", "[0, 1, 2, 3]")),
        "a",
        ("The second argument is a stopping point.", "The stop value itself is excluded."),
    ),
    completion(
        "slice",
        "05. Slicing a string",
        2,
        'Fill the blank with a slice that takes the first three characters.\n\nword = "python"\nprint(word[___])',
        [":3", "0:3"],
        ("A slice uses a colon between its endpoints.", "A slice excludes the stop index."),
    ),
    quiz(
        "default",
        "06. Function defaults",
        2,
        "What does this print?\n\ndef add(a, b=2):\n    return a + b\n\nprint(add(5))",
        (("a", "5"), ("b", "7"), ("c", "TypeError")),
        "b",
        ("Check whether the second argument has a default.", "The call uses 2 for b."),
    ),
    completion(
        "comp",
        "07. Filter a comprehension",
        3,
        "Fill the blank with a condition that keeps even numbers.\n\n[n for n in range(10) if ___]",
        ["n % 2 == 0", "n%2==0", "0 == n % 2"],
        ("Check the remainder after division by 2.", "Even numbers have a remainder of zero."),
    ),
    quiz(
        "alias",
        "08. List aliases",
        3,
        "What does this print?\n\na = [1]\nb = a\nb.append(2)\nprint(a)",
        (("a", "[1]"), ("b", "[2]"), ("c", "[1, 2]")),
        "c",
        (
            "Assigning a list to another variable does not copy it.",
            "Both names point to the same list.",
        ),
    ),
)


def catalogue():
    # Keep the original UUIDs, including for learners who already have attempts and XP.
    for key, title, difficulty, prompt, kind, choices, answer_spec, hints in ORIGINAL_EXERCISES:
        yield (
            uuid5(NAMESPACE_URL, f"codeloop-demo/python-basics/v1/{key}"),
            {
                "title": title,
                "topic": TOPIC,
                "difficulty": difficulty,
                **teaching_fields(key, prompt),
                "kind": kind,
                "options": choices,
                "answer_spec": answer_spec,
                "base_xp": difficulty * 10,
            },
            hints,
        )

    for topic, lessons in TOPICS.items():
        for lesson in lessons:
            pk = uuid5(NAMESPACE_URL, f"codeloop/{topic}/v2/{lesson.key}")
            yield pk, {"topic": topic, **lesson.fields()}, lesson.hints


class Command(BaseCommand):
    help = "Seed the Python practice catalogue and optionally create a verified development user."

    def add_arguments(self, parser):
        parser.add_argument("--demo-user", action="store_true")

    @transaction.atomic
    def handle(self, *args, **options):
        created_count = 0
        entries = list(catalogue())
        existing = set(
            Exercise.objects.filter(pk__in=[pk for pk, _, _ in entries]).values_list(
                "pk", flat=True
            )
        )
        for pk, fields, hints in entries:
            if pk in existing:
                continue
            exercise, created = Exercise.objects.get_or_create(pk=pk, defaults=fields)
            if created:
                for order, content in enumerate(hints, start=1):
                    Hint.objects.create(exercise=exercise, order=order, content=content)
                exercise.is_active = True
                exercise.save(update_fields=["is_active"])
                created_count += 1

        if options["demo_user"]:
            self.create_demo_user()
        self.stdout.write(
            self.style.SUCCESS(f"Added {created_count} of {len(entries)} Python exercises.")
        )

    def create_demo_user(self):
        if not settings.DEBUG:
            raise CommandError("--demo-user is available only in the development profile.")
        users = get_user_model().objects
        existing = users.filter(username=DEMO_USERNAME).first()
        if existing:
            if not EmailAddress.objects.filter(
                user=existing, email=DEMO_EMAIL, verified=True
            ).exists():
                raise CommandError("The demo username is already in use.")
            return
        if (
            users.filter(email__iexact=DEMO_EMAIL).exists()
            or EmailAddress.objects.filter(email__iexact=DEMO_EMAIL).exists()
        ):
            raise CommandError("The demo email is already in use.")
        password = os.environ.get("CODELOOP_DEMO_PASSWORD")
        if not password:
            raise CommandError("Set CODELOOP_DEMO_PASSWORD to create the demo user.")
        user = get_user_model()(username=DEMO_USERNAME, email=DEMO_EMAIL)
        try:
            validate_password(password, user)
            user.set_password(password)
            user.save()
            EmailAddress.objects.create(user=user, email=DEMO_EMAIL, verified=True, primary=True)
        except ValidationError as error:
            raise CommandError(" ".join(error.messages)) from error
        except IntegrityError as error:
            raise CommandError("The demo username or email is already in use.") from error
