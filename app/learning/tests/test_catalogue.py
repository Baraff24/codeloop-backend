import ast
import io
from collections import Counter
from contextlib import redirect_stdout

from django.core.management import call_command
from django.test import TestCase

from learning.models import Exercise, ExerciseKind, normalize_answer

TOPICS = {"python-basics", "strings", "lists", "loops", "functions"}
# What each guided exercise must print (or evaluate to), by its title number.
EXPECTED = {
    "02": "7",
    "05": "HELLO",
    "07": "[1, 2, 3]",
    "09": "4\n5\n6",
    "11": "8",
    "13": "42",
    "15": "pyt",
    "18": "[1, 2, 3]",
    "20": "6",
    "22": "8",
    "24": "guest",
    "25": "nohtyp",
    "27": "[0, 2, 4, 6, 8]",
    "30": "0 a\n1 b",
    "32": "1",
}


def run(code):
    """Return what the code prints, the value of a final expression and the error it raises."""
    output, namespace, value, error = io.StringIO(), {}, None, None
    with redirect_stdout(output):
        try:
            tree = ast.parse(code)
            last = tree.body.pop() if isinstance(tree.body[-1], ast.Expr) else None
            exec(compile(tree, "exercise", "exec"), namespace)
            if last is not None:
                value = eval(compile(ast.Expression(last.value), "exercise", "eval"), namespace)
        except Exception as exception:
            error = type(exception).__name__
    return output.getvalue().strip(), repr(value), error


class CatalogueContentTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_codeloop", verbosity=0)
        cls.exercises = list(Exercise.objects.prefetch_related("hints"))

    def code_of(self, item):
        instruction, separator, code = item.prompt.partition("\n\n")
        self.assertTrue(instruction and separator and code.strip(), item.title)
        self.assertNotIn("\n", instruction, item.title)
        self.assertNotIn("___", instruction, item.title)
        blanks = 1 if item.kind == ExerciseKind.GUIDED_COMPLETION else 0
        self.assertEqual(code.count("___"), blanks, item.title)
        return code

    def test_format_coverage_and_teaching_text(self):
        self.assertEqual(len(self.exercises), 32)
        levels = Counter(item.difficulty for item in self.exercises)
        self.assertEqual(levels, {1: 11, 2: 11, 3: 10})
        for level in levels:
            items = [item for item in self.exercises if item.difficulty == level]
            self.assertEqual({item.topic for item in items}, TOPICS)
            self.assertEqual({item.kind for item in items}, set(ExerciseKind.values))
        for item in self.exercises:
            with self.subTest(item.title):
                item.full_clean(validate_constraints=False)
                self.code_of(item)
                self.assertIn(len(item.hints.all()), (2, 3))
                self.assertTrue(item.explanation.strip())
                self.assertEqual(item.base_xp, item.difficulty * 10)
                feedback = item.answer_spec["feedback"]
                if item.kind == ExerciseKind.CODE_QUIZ:
                    wrong = {option["id"] for option in item.options}
                    wrong.remove(item.answer_spec["correct_option"])
                    self.assertEqual(set(feedback), wrong)
                else:
                    self.assertIn(len(feedback), (1, 2))

    def test_quiz_answers_match_what_the_code_does(self):
        for item in self.exercises:
            if item.kind != ExerciseKind.CODE_QUIZ:
                continue
            with self.subTest(item.title):
                output, _, error = run(self.code_of(item))
                matching = [o["id"] for o in item.options if o["text"] == (error or output)]
                self.assertEqual(matching, [item.answer_spec["correct_option"]])

    def test_guided_answers_work_and_listed_mistakes_do_not(self):
        for item in self.exercises:
            if item.kind != ExerciseKind.GUIDED_COMPLETION:
                continue
            with self.subTest(item.title):
                code = self.code_of(item)
                accepted = item.answer_spec["accepted_answers"]
                self.assertLessEqual(len(accepted), 20)
                self.assertEqual(len(set(accepted)), len(accepted))
                expected = EXPECTED[item.title[:2]]
                for answer in accepted:
                    output, value, error = run(code.replace("___", answer))
                    self.assertIsNone(error, answer)
                    # 27 is a bare expression, so its result is the value instead of output.
                    self.assertEqual(output or value, expected, answer)
                for answer in item.answer_spec["feedback"]:
                    wrong = run(code.replace("___", normalize_answer(answer)))
                    self.assertTrue(wrong[2] or (wrong[0] or wrong[1]) != expected, answer)
