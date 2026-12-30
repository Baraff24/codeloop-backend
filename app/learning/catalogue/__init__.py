"""Version 2 additions. Published identities depend only on topic, version and key."""

from . import (
    basics,
    data_processing,
    debugging,
    decisions,
    dictionaries,
    functions,
    lists,
    loops,
    sets_and_tuples,
    strings,
)

TOPICS = {
    "python-basics": basics.LESSONS,
    "strings": strings.LESSONS,
    "decisions": decisions.LESSONS,
    "loops": loops.LESSONS,
    "lists": lists.LESSONS,
    "dictionaries": dictionaries.LESSONS,
    "sets-and-tuples": sets_and_tuples.LESSONS,
    "functions": functions.LESSONS,
    "debugging": debugging.LESSONS,
    "data-processing": data_processing.LESSONS,
}
