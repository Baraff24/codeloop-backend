import os
from uuid import NAMESPACE_URL, uuid5

from allauth.account.models import EmailAddress
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError, transaction

from learning.models import Exercise, ExerciseKind, Hint

DEMO_USERNAME = "codeloop-demo"
DEMO_EMAIL = "demo@codeloop.example"
V1_KEYS = ("arithmetic", "length", "print", "range", "slice", "default", "comp", "alias")


def quiz(key, title, topic, difficulty, prompt, choices, correct, *, feedback, hints, why):
    options = [{"id": option_id, "text": text} for option_id, text in zip("abcd", choices)]
    return (
        key,
        {
            "title": title,
            "topic": topic,
            "difficulty": difficulty,
            "prompt": prompt,
            "kind": ExerciseKind.CODE_QUIZ,
            "options": options,
            "answer_spec": {"correct_option": correct, "feedback": feedback},
            "explanation": why,
        },
        hints,
    )


def completion(key, title, topic, difficulty, prompt, accepted, *, feedback, hints, why):
    return (
        key,
        {
            "title": title,
            "topic": topic,
            "difficulty": difficulty,
            "prompt": prompt,
            "kind": ExerciseKind.GUIDED_COMPLETION,
            "options": [],
            "answer_spec": {"accepted_answers": accepted, "feedback": feedback},
            "explanation": why,
        },
        hints,
    )


# Published exercises are frozen: editing one here changes nothing where it is already seeded.
# To change one, give it a new key and archive the row of the old key in handle().
EXERCISES = (
    # Level 1
    quiz(
        "arithmetic",
        "01. Arithmetic order",
        "python-basics",
        1,
        "What does this print?\n\nprint(2 + 3 * 4)",
        ("20", "14", "24"),
        "b",
        feedback={
            "a": "This works from left to right. Do all the operators here have the same priority?",
            "c": "Check which operator sits between each pair of numbers. Only one is `*`.",
        },
        hints=("Multiplication runs before addition.", "First find the value of 3 times 4."),
        why="`*` has higher precedence than `+`, so Python computes `3 * 4` first and adds 2 "
        "to that result.",
    ),
    completion(
        "print",
        "02. Print a variable",
        "python-basics",
        1,
        "Fill the blank with the variable name to print the value 7.\n\nx = 7\nprint(___)",
        ["x", "(x)"],
        feedback={
            '"x"': "Quotes make a piece of text, not a reference to a variable.",
            "'x'": "Quotes make a piece of text, not a reference to a variable.",
        },
        hints=(
            "Use the name on the left of the assignment.",
            "Do not surround the variable with quotes.",
        ),
        why="A name without quotes is looked up, so `print` receives the value stored in it. "
        "With quotes it would receive the letter itself.",
    ),
    quiz(
        "reassign",
        "03. Update a variable",
        "python-basics",
        1,
        "What does this print?\n\nscore = 5\nscore = score + 2\nprint(score)",
        ("5", "7", "score + 2"),
        "b",
        feedback={
            "a": "That is the first value. Does the second line leave `score` unchanged?",
            "c": "Python evaluates the right side of `=` before storing anything.",
        },
        hints=("Read the lines from top to bottom.", "The right side uses the old value."),
        why="Python evaluates `score + 2` with the old value and then binds `score` to the "
        "result, replacing what it held before.",
    ),
    quiz(
        "concat",
        "04. Joining strings",
        "strings",
        1,
        'What does this print?\n\nprint("2" + "3")',
        ("5", "23", "TypeError"),
        "b",
        feedback={
            "a": "Look at the quotes. Are these values numbers?",
            "c": "`+` is allowed between two values of this type. Think about what it does.",
        },
        hints=("Quoted digits are text.", "`+` behaves differently for text and numbers."),
        why="Both values are strings, and `+` on strings concatenates them instead of adding.",
    ),
    completion(
        "upper",
        "05. Uppercase text",
        "strings",
        1,
        "Fill the blank with a method name that prints `HELLO`.\n\n"
        'word = "hello"\nprint(word.___())',
        ["upper", "swapcase"],
        feedback={
            "capitalize": "That method uppercases only the first letter of the text. Every letter must "
            "change.",
            "title": "That method uppercases only the first letter of each word.",
        },
        hints=("Strings have methods that change letter case.", "Think of the word uppercase."),
        why="`str.upper` returns a new string with every letter converted to uppercase.",
    ),
    quiz(
        "length",
        "06. List length",
        "lists",
        1,
        'What does this print?\n\nprint(len(["a", "b", "c"]))',
        ("2", "4", "3"),
        "c",
        feedback={
            "a": "Indexes start at 0, but `len` does not report the last index.",
            "b": "Brackets and commas are not elements. Count only the values.",
        },
        hints=(
            "Count the elements between the brackets.",
            "Each quoted string counts as one element.",
        ),
        why="`len` returns the number of elements in the list, not the highest index.",
    ),
    completion(
        "append",
        "07. Add to a list",
        "lists",
        1,
        "Fill the blank with a method name that adds `3` to the end of the list.\n\n"
        "numbers = [1, 2]\nnumbers.___(3)\nprint(numbers)",
        ["append"],
        feedback={
            "add": "`add` belongs to another collection type. Lists use a different name.",
            "extend": "`extend` expects a collection of items, not a single number.",
        },
        hints=("The method changes the list itself.", "It puts one item at the end."),
        why="`list.append` adds its argument as one new element at the end of the same list.",
    ),
    quiz(
        "repeat",
        "08. Counting with range",
        "loops",
        1,
        'What does this print?\n\nfor i in range(3):\n    print(i, end=" ")',
        ("1 2 3", "0 1 2", "0 1 2 3"),
        "b",
        feedback={
            "a": "Where does `range` start when you give it a single number?",
            "c": "Check whether `range` includes the number you pass to it.",
        },
        hints=("`range` with one argument has a default start.", "The stop value is not included."),
        why="`range(3)` starts at 0 and stops before 3, giving three values.",
    ),
    completion(
        "loopvar",
        "09. Loop over a list",
        "loops",
        1,
        "Fill the blank with the loop variable so that each number is printed.\n\n"
        "for ___ in [4, 5, 6]:\n    print(number)",
        ["number", "(number)"],
        feedback={
            "n": "The loop body uses a specific name. The loop must define that same name.",
            "numbers": "Compare your spelling with the name used inside the loop.",
        },
        hints=("Look at what the body prints.", "The name after `for` receives each item."),
        why="On each pass, `for` binds the next item to its loop variable, which the body "
        "then reads by the same name.",
    ),
    quiz(
        "call",
        "10. Call a function",
        "functions",
        1,
        'What does this print?\n\ndef greet():\n    return "hi"\n\nprint(greet())',
        ("greet", "hi", "None"),
        "b",
        feedback={
            "a": "The parentheses run the function. What matters is what comes back.",
            "c": "That is what you get without a `return` value. Look inside the function.",
        },
        hints=("`greet()` runs the function body.", "`return` hands a value back to the caller."),
        why="Calling `greet()` produces its return value, and that value is what `print` shows.",
    ),
    completion(
        "return",
        "11. Return a result",
        "functions",
        1,
        "Fill the blank with the keyword that sends the result back to the caller.\n\n"
        "def double(n):\n    ___ n * 2\n\nprint(double(4))",
        ["return"],
        feedback={
            "print": "Showing a value is not the same as handing it back to the caller.",
            "yield": "That keyword turns the function into a generator. You need a plain result.",
        },
        hints=("The caller prints whatever the function gives back.", "The keyword starts with r."),
        why="`return` ends the function and gives its value to the caller. Without it the "
        "function returns `None`.",
    ),
    # Level 2
    quiz(
        "division",
        "12. Quotient and remainder",
        "python-basics",
        2,
        "What does this print?\n\nprint(7 // 2, 7 % 2)",
        ("3.5 1", "3 1", "1 3"),
        "b",
        feedback={
            "a": "`//` is not the same operator as `/`. What kind of division does it do?",
            "c": "Check which operator gives the whole part and which gives what is left over.",
        },
        hints=("`//` drops the fractional part here.", "`%` is the remainder of the division."),
        why="`//` is floor division and `%` is the remainder: 2 fits into 7 three times with "
        "1 left over.",
    ),
    completion(
        "convert",
        "13. Text to number",
        "python-basics",
        2,
        "Fill the blank with a function that turns the text into a whole number, so that this "
        "prints `42`.\n\n"
        'age = "41"\nprint(___(age) + 1)',
        ["int"],
        feedback={
            "str": "`age` is already text, and text cannot be added to a number.",
            "float": "That converts to a number with a decimal point, which prints differently.",
        },
        hints=("The text must become a number first.", "You need a whole number."),
        why="`int` parses the text into a whole number, so `+` can do arithmetic.",
    ),
    quiz(
        "truthy",
        "14. Truth of a value",
        "python-basics",
        2,
        'What does this print?\n\ncount = 0\n\nif count:\n    print("some")\nelse:\n'
        '    print("none")',
        ("some", "none", "0"),
        "b",
        feedback={
            "a": "A variable existing is not enough for `if`. Its value is what gets tested.",
            "c": "Look at what each branch prints. Neither prints the variable.",
        },
        hints=("`if` tests whether a value counts as true.", "Think about how zero is treated."),
        why="Zero counts as false in a condition, so Python runs the `else` branch.",
    ),
    completion(
        "slice",
        "15. Slicing a string",
        "strings",
        2,
        'Fill the blank with a slice that takes the first three characters.\n\nword = "python"\n'
        "print(word[___])",
        [
            ":3",
            "0:3",
            ": 3",
            "0 : 3",
            "0: 3",
            ":3:",
            "0:3:",
            "0 :3",
            ":-3",
            "0:-3",
            ":3:1",
            "0:3:1",
        ],
        feedback={
            "3": "A single index picks one character. You need a range of them.",
            "0:2": "Remember that the stop index is left out of the result.",
        },
        hints=("A slice uses a colon between its endpoints.", "A slice excludes the stop index."),
        why="A slice runs from the start index up to, but not including, the stop index, so it "
        "covers indexes 0, 1 and 2.",
    ),
    quiz(
        "immutable",
        "16. Strings do not change",
        "strings",
        2,
        'What does this print?\n\npet = "cat"\npet.upper()\nprint(pet)',
        ("CAT", "cat", "Cat"),
        "b",
        feedback={
            "a": "The method produces a result. Is that result stored anywhere?",
            "c": "`upper` is not the method that capitalizes only the first letter.",
        },
        hints=("String methods return a new string.", "Look for an assignment on the second line."),
        why="Strings are immutable: `upper` returns a new string, and this code throws it away.",
    ),
    quiz(
        "negative",
        "17. Negative index",
        "lists",
        2,
        "What does this print?\n\nvalues = [10, 20, 30]\nprint(values[-1])",
        ("10", "30", "IndexError"),
        "b",
        feedback={
            "a": "A minus sign changes which end you count from.",
            "c": "Negative indexes are valid in Python. Think about what they count from.",
        },
        hints=(
            "Negative indexes count from the end.",
            "`-0` is the same as `0`, so counting from the end starts at `-1`.",
        ),
        why="Index `-1` refers to the last element of a list.",
    ),
    completion(
        "sort",
        "18. Sort in place",
        "lists",
        2,
        "Fill the blank with a method name that puts the list in ascending order.\n\n"
        "numbers = [3, 1, 2]\nnumbers.___()\nprint(numbers)",
        ["sort"],
        feedback={
            "sorted": "That is a built-in function, not a list method.",
            "reverse": "That flips the current order without comparing the values.",
        },
        hints=("The method changes the list itself.", "Its name is the verb for ordering."),
        why="`list.sort` reorders the list in place and returns `None`, unlike `sorted`, which "
        "builds a new list.",
    ),
    quiz(
        "range",
        "19. Loop boundaries",
        "loops",
        2,
        "What does this print?\n\nprint(list(range(1, 4)))",
        ("[1, 2, 3]", "[1, 2, 3, 4]", "[0, 1, 2, 3]"),
        "a",
        feedback={
            "b": "Check whether the second argument is itself produced.",
            "c": "The first argument sets where the sequence begins.",
        },
        hints=("The second argument is a stopping point.", "The stop value itself is excluded."),
        why="`range(start, stop)` includes the start and excludes the stop.",
    ),
    completion(
        "total",
        "20. Running total",
        "loops",
        2,
        "Fill the blank with an operator so that the loop adds up all the numbers.\n\n"
        "total = 0\nfor n in [1, 2, 3]:\n    total ___ n\nprint(total)",
        ["+="],
        feedback={
            "=": "This replaces the total on every pass, so only one number survives.",
            "=+": "The order of the two characters matters. This assigns a positive `n`.",
        },
        hints=("Each pass must keep the previous total.", "Use an augmented assignment."),
        why="`total += n` adds `n` to the current value, so the sum builds up across passes.",
    ),
    quiz(
        "default",
        "21. Function defaults",
        "functions",
        2,
        "What does this print?\n\ndef add(a, b=2):\n    return a + b\n\nprint(add(5))",
        ("5", "7", "TypeError"),
        "b",
        feedback={
            "a": "Only one argument was passed, but `b` still has a value inside the function.",
            "c": "Look at the signature. Is every parameter required?",
        },
        hints=("Check whether the second argument has a default.", "The call uses 2 for b."),
        why="A parameter with a default is optional, so `b` is 2 when the call leaves it out.",
    ),
    completion(
        "keyword",
        "22. Keyword arguments",
        "functions",
        2,
        "Fill the blank with a keyword argument that sets `base` to 2.\n\n"
        "def power(base, exp):\n    return base ** exp\n\nprint(power(exp=3, ___))",
        ["base=2", "base = 2", "base= 2", "base =2"],
        feedback={
            "2": "A positional argument cannot follow a keyword argument.",
            "base==2": "`==` compares two values. A keyword argument needs a different symbol.",
        },
        hints=("Name the parameter in the call.", "The form is `name=value`."),
        why="Keyword arguments are matched by name, so their order in the call does not matter.",
    ),
    # Level 3
    quiz(
        "identity",
        "23. Equal or identical",
        "python-basics",
        3,
        "What does this print?\n\na = [1]\nb = [1]\nprint(a == b, a is b)",
        ("True True", "True False", "False False"),
        "b",
        feedback={
            "a": "`[1]` is written twice. How many list objects does that make?",
            "c": "`==` does not ask whether two names refer to one object.",
        },
        hints=("`==` compares contents.", "`is` asks whether both names refer to one object."),
        why="The two lists have equal contents, so `==` is true, but they are separate objects, "
        "so `is` is false.",
    ),
    completion(
        "fallback",
        "24. Fallback value",
        "python-basics",
        3,
        "Fill the blank with an operator that prints `guest` when the name is empty.\n\n"
        'name = ""\nprint(name ___ "guest")',
        ["or"],
        feedback={
            "and": "That operator stops at the first false value, which here is the empty name.",
            "==": "A comparison gives `True` or `False`, not one of the two strings.",
        },
        hints=("An empty string counts as false.", "A boolean operator returns one of its values."),
        why="`or` returns its first truthy operand, or the last one. The empty string is falsy, "
        "so the result is the fallback.",
    ),
    completion(
        "reverse",
        "25. Reverse a string",
        "strings",
        3,
        'Fill the blank with a slice that prints the word backwards.\n\nword = "python"\n'
        "print(word[___])",
        ["::-1", ":: -1", ": : -1", "-1::-1", "5::-1", "-1:-7:-1"],
        feedback={
            "-1": "A single index gives one character. You need a whole slice.",
            ":-1": "With one colon, that number is read as the stop position.",
        },
        hints=("A slice can have a third part.", "The third part is the step."),
        why="A step of `-1` walks the string from its end to its beginning.",
    ),
    quiz(
        "join",
        "26. Split and join",
        "strings",
        3,
        'What does this print?\n\nwords = "a b c".split()\nprint("-".join(words))',
        ("a b c", "a-b-c", "-a-b-c-"),
        "b",
        feedback={
            "a": "The original spaces are gone after `split`. Look at what `join` is called on.",
            "c": "Think about where `join` places the separator relative to the items.",
        },
        hints=("`split` makes a list of words.", "`join` puts the string between the items."),
        why="`split` breaks the text on whitespace, and `join` places the separator only "
        "between neighbouring items.",
    ),
    completion(
        "comp",
        "27. Filter a comprehension",
        "lists",
        3,
        "Fill the blank with a condition that keeps even numbers.\n\n[n for n in range(10) if ___]",
        [
            "n % 2 == 0",
            "n%2==0",
            "0 == n % 2",
            "0==n%2",
            "n % 2 != 1",
            "n%2!=1",
            "not n % 2",
            "not n%2",
            "n%2 == 0",
            "n % 2==0",
            "(n % 2) == 0",
            "(n%2)==0",
            "(n % 2 == 0)",
            "not (n % 2)",
            "n % 2 < 1",
            "n%2 != 1",
            "n & 1 == 0",
            "not n & 1",
        ],
        feedback={
            "n % 2 == 1": "This keeps the numbers that leave something over when halved.",
            "n / 2 == 0": "`/` gives the quotient. You need what is left over after dividing.",
        },
        hints=(
            "Check the remainder after division by 2.",
            "Even numbers have a remainder of zero.",
        ),
        why="An even number leaves no remainder when divided by 2, and the comprehension keeps "
        "only the items for which the condition is true.",
    ),
    quiz(
        "alias",
        "28. List aliases",
        "lists",
        3,
        "What does this print?\n\na = [1]\nb = a\nb.append(2)\nprint(a)",
        ("[1]", "[2]", "[1, 2]"),
        "c",
        feedback={
            "a": "This assumes `b = a` made a copy. What does assignment really copy?",
            "b": "`append` adds to a list. It does not replace what is already there.",
        },
        hints=(
            "Look at what `b = a` does: is a new list created?",
            "Both names point to the same list.",
        ),
        why="`b = a` gives the same list a second name, so a change made through `b` is visible "
        "through `a`.",
    ),
    quiz(
        "break",
        "29. Leave a loop early",
        "loops",
        3,
        "What does this print?\n\nfor n in range(5):\n    if n == 3:\n        break\n\n"
        '    print(n, end=" ")',
        ("0 1 2", "0 1 2 3", "0 1 2 4"),
        "a",
        feedback={
            "b": "Compare the position of `break` with the position of `print` in the body.",
            "c": "That is what skipping one pass looks like. `break` does something stronger.",
        },
        hints=("`break` ends the whole loop.", "The check runs before the `print`."),
        why="`break` leaves the loop immediately, so nothing is printed for 3 or any later value.",
    ),
    completion(
        "enumerate",
        "30. Index and item",
        "loops",
        3,
        "Fill the blank with a function name that pairs each letter with its position.\n\n"
        'for i, letter in ___(["a", "b"]):\n    print(i, letter)',
        ["enumerate"],
        feedback={
            "range": "`range` works with numbers and cannot walk through a list.",
            "zip": "With one list, that gives only the items, with no positions.",
        },
        hints=("Each step must give two values.", "The function numbers the items of a list."),
        why="`enumerate` yields an (index, item) pair for every element, which the loop unpacks "
        "into two names.",
    ),
    quiz(
        "shared",
        "31. Shared default list",
        "functions",
        3,
        "What does this print?\n\ndef add(item, box=[]):\n    box.append(item)\n    return box\n\n"
        "add(1)\nprint(add(2))",
        ("[2]", "[1, 2]", "[1]"),
        "b",
        feedback={
            "a": "This assumes each call gets a fresh list. When is a default value created?",
            "c": "The second call appends too. Its item cannot be missing.",
        },
        hints=("A default value is evaluated once.", "Both calls omit `box`."),
        why="The default list is created when the function is defined and reused by every call "
        "that omits `box`.",
    ),
    completion(
        "scope",
        "32. Change a global",
        "functions",
        3,
        "Fill the blank with the keyword that lets the function update the outer variable.\n\n"
        "count = 0\n\ndef bump():\n    ___ count\n    count += 1\n\nbump()\nprint(count)",
        ["global"],
        feedback={
            "nonlocal": "That keyword is for a variable of an enclosing function, not the module.",
            "return": "That leaves the function early and `count` stays a local name.",
        },
        hints=("Assigning inside a function makes a local name.", "`count` lives at module level."),
        why="Without a declaration, `count += 1` treats `count` as local. `global` makes the "
        "name refer to the module variable.",
    ),
)


class Command(BaseCommand):
    help = "Seed the Python practice catalogue and optionally create a verified development user."

    def add_arguments(self, parser):
        parser.add_argument("--demo-user", action="store_true")

    @transaction.atomic
    def handle(self, *args, **options):
        # Archive the first catalogue version. Its attempts and XP stay in place.
        Exercise.objects.filter(
            pk__in=[
                uuid5(NAMESPACE_URL, f"codeloop-demo/python-basics/v1/{key}") for key in V1_KEYS
            ],
            is_active=True,
        ).update(is_active=False)
        created_count = 0
        for key, content, hints in EXERCISES:
            exercise, created = Exercise.objects.get_or_create(
                pk=uuid5(NAMESPACE_URL, f"codeloop-demo/v2/{key}"),
                defaults={**content, "base_xp": content["difficulty"] * 10},
            )
            if created:
                for order, hint in enumerate(hints, start=1):
                    Hint.objects.create(exercise=exercise, order=order, content=hint)
                exercise.is_active = True
                exercise.save(update_fields=["is_active"])
                created_count += 1

        if options["demo_user"]:
            self.create_demo_user()
        self.stdout.write(
            self.style.SUCCESS(f"Added {created_count} of {len(EXERCISES)} demo exercises.")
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
