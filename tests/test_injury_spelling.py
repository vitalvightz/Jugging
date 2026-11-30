import pytest

from fightcamp import injury_spelling
from fightcamp.injury_scoring import score_injury_phrase
from fightcamp.injury_spelling import COMMON_WORDS, correct_injury_spelling, correct_word
from fightcamp.injury_synonyms import INJURY_SYNONYM_MAP, LOCATION_MAP, parse_injury_phrase


@pytest.mark.parametrize("typo, expected", [
    ("shoudler pain", "shoulder pain"),
    ("sore shoudler", "sore shoulder"),
    ("elbwo hurts", "elbow hurts"),
    ("kneee pain", "knee pain"),
    ("sprained ankel", "sprained ankle"),
    ("left angkle", "left ankle"),
    ("my wirst", "my wrist"),
    ("lower bakc pain", "lower back pain"),
    ("rotater cuff", "rotator cuff"),
    ("my calff is tight", "my calf is tight"),
    ("groine strain", "groin strain"),
    ("neck strian", "neck strain"),
    ("biceps tendonitus", "biceps tendonitis"),
    ("torn hamstrnig", "torn hamstring"),
    ("achillies", "achilles"),
    ("concusion", "concussion"),
    ("disloacted shoulder", "dislocated shoulder"),
    ("fractred wrist", "fractured wrist"),
    ("swolen knee", "swollen knee"),
    ("brused rib", "bruised rib"),
    ("numbnes in hand", "numbness in hand"),
    ("stiff nekc", "stiff neck"),
    ("tight hip flexr", "tight hip flexor"),
    ("sooore knee", "sore knee"),
])
def test_recovers_misspelt_areas_and_injury_types(typo, expected):
    assert correct_injury_spelling(typo) == expected


@pytest.mark.parametrize("text", [
    "pain landing at an angle",   # angle is a word, not a misspelt ankle
    "feels sore when running",
    "heal slowly after training",
    "i feel fine",
    "sparring and spin drills",
    "tigh pain",                  # tight or thigh: ambiguous, left alone
    "thign",                      # thigh or thing: ambiguous, left alone
    "bench press",
    "my knee got kneed",
    "avoid running because knee pain flares",  # inflection, not a typo of "flare"
    "knee flared up",
    "tighter calves",
])
def test_leaves_real_words_and_ambiguous_typos_alone(text):
    assert correct_injury_spelling(text) == text


def test_unchanged_text_is_returned_as_is():
    text = "Left Knee Pain"
    assert correct_injury_spelling(text) is text


def test_known_injury_vocabulary_is_never_rewritten():
    phrases = [*LOCATION_MAP, *(syn for syns in INJURY_SYNONYM_MAP.values() for syn in [*syns])]
    changed = {phrase: correct_injury_spelling(phrase.lower()) for phrase in phrases}
    assert {phrase: fixed for phrase, fixed in changed.items() if fixed != phrase.lower()} == {}


def test_common_words_are_never_rewritten():
    assert all(correct_word(word) == word for word in COMMON_WORDS)


@pytest.mark.parametrize("note, injury_type, location", [
    ("shoudler pain", "pain", "shoulder"),
    ("sprained ankel", "sprain", "ankle"),
    ("neck strian", "strain", "neck"),
])
def test_plan_parser_recovers_typos(note, injury_type, location):
    assert parse_injury_phrase(note) == (injury_type, location)


def test_typos_are_repaired_before_negation():
    assert parse_injury_phrase("no shoudler pain") == (None, None)
    assert score_injury_phrase("not sprianed")["injury_type"] == "unspecified"
    assert score_injury_phrase("sprianed")["injury_type"] == "sprain"


@pytest.mark.parametrize("a, b", [
    ("shoudler", "shoulder"), ("ankel", "ankle"), ("kneee", "knee"), ("abc", "xyz"), ("", "knee"),
])
def test_pure_python_distance_matches_rapidfuzz(monkeypatch, a, b):
    expected = injury_spelling._distance(a, b, 2)
    monkeypatch.setattr(injury_spelling, "_DamerauLevenshtein", None)
    assert injury_spelling._distance(a, b, 2) == expected
