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
    # Real medical wording from the triage tables must never be "fixed".
    "retinal detachment",
    "shortness of breath",
    "grade 3 mcl",
    "grade 3 ligament tear",
    "snow angel",                 # exercise-bank word, not a misspelt ankle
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


@pytest.mark.parametrize("typo, expected", [
    ("tngling in fingers", "tingling in fingers"),
    ("numbess in hand", "numbness in hand"),
    ("dizy after sparring", "dizzy after sparring"),
])
def test_recovers_misspelt_red_flag_symptoms(typo, expected):
    assert correct_injury_spelling(typo) == expected


def test_medical_symptom_report_recovers_typos_but_respects_negation():
    from fightcamp.injury_danger_terms import reported_medical_symptoms

    assert reported_medical_symptoms("numbess in my hand") == reported_medical_symptoms("numbness in my hand")
    assert reported_medical_symptoms("no numbess") == ()


def test_every_word_in_the_injury_and_triage_tables_is_protected():
    from fightcamp import injury_danger_terms

    protected = injury_spelling._protected_words()
    for phrase in [*injury_danger_terms.DANGER_TERM_ROUTES, *injury_danger_terms.MEDICAL_SYMPTOM_PHRASES]:
        assert correct_injury_spelling(phrase) == phrase
    assert {"detachment", "shortness", "grade", "retinal"} <= protected


def test_generated_word_list_has_no_ids_or_hashes():
    from fightcamp.config import DATA_DIR

    words = [line for line in (DATA_DIR / "injury_spelling_words.txt").read_text(encoding="utf-8").splitlines()
             if line and not line.startswith("#")]
    assert len(words) > 1000
    assert all(word.isalpha() and word.islower() for word in words)
    assert not {"bafc", "bbfb", "dbcd"} & set(words)
