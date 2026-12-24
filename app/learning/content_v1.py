"""Frozen teaching copy for the v1 seed and data migration. Add new versions separately."""

CONTENT = {
    "arithmetic": (
        "expressions",
        "Multiplication comes first. 2 + 12 gives 14.",
        {
            "a": "Check which operator runs first. Do you need to add 2 and 3 first?",
            "c": "Only two numbers are multiplied. Which ones are they?",
        },
    ),
    "length": (
        "lists",
        "The list contains three strings. len counts all of them.",
        {
            "a": "You may have found the last index. How many items are there?",
            "b": "Brackets delimit the list. Count only the quoted items.",
        },
    ),
    "print": ("variables", "The name x refers to 7. Quoting the name would print a letter.", {}),
    "range": (
        "sequences",
        "The start is included and the stop is excluded, giving 1, 2 and 3.",
        {
            "b": "Does range include the stopping value?",
            "c": "Check the first argument. Does the sequence start at zero?",
        },
    ),
    "slice": ("sequences", "The slice includes indices 0, 1 and 2, producing 'pyt'.", {}),
    "default": (
        "functions",
        "The call supplies 5 for a. Python uses the default 2 for b, so the result is 7.",
        {
            "a": "You used a alone. What value does b have when the call leaves it out?",
            "c": "Does the function require both arguments at call time?",
        },
    ),
    "comp": (
        "expressions",
        "Even numbers have zero remainder when divided by two. This keeps 0, 2, 4, 6 and 8.",
        {},
    ),
    "alias": (
        "lists",
        "Both names refer to the same list. Appending through b also changes what a shows.",
        {
            "a": "Does assignment make a copy or create another name for the same list?",
            "b": "Does append replace the existing item?",
        },
    ),
}


def teaching_fields(key, prompt):
    task, _, code = prompt.partition("\n\n")
    skill, explanation, feedback = CONTENT[key]
    return dict(
        prompt=task,
        code_snippet=code,
        skill=skill,
        explanation=explanation,
        feedback_by_option=feedback,
    )
