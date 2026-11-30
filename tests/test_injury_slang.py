"""Slang and crude body-area / injury words athletes actually type."""

import pytest

from fightcamp.injury_spelling import correct_injury_spelling
from fightcamp.injury_synonyms import (
    INJURY_SYNONYM_MAP,
    LOCATION_MAP,
    SLANG_INJURY_SYNONYMS,
    SLANG_LOCATION_MAP,
    canonicalize_locations,
    parse_injury_phrase,
)


@pytest.mark.parametrize("text, location", [
    ("kicked in the dick", "groin"),
    ("took a cup shot", "groin"),
    ("bruised testicles", "groin"),
    ("my balls are swollen", "groin"),
    ("bruised my bum", "glutes"),
    ("bum cheek is tight", "glutes"),
    ("sore tits from sparring", "chest"),
    ("pain in my gut", "core"),
    ("noggin got clocked", "head"),
    ("schnozz is swollen", "face"),
    ("bingo wings are sore", "triceps"),
])
def test_slang_body_areas_resolve(text, location):
    assert location in canonicalize_locations(text)


@pytest.mark.parametrize("text, expected", [
    ("my left knee is fucked", ("pain", "knee")),
    ("got whacked on the shin", ("contusion", "shin")),
    ("crick in my neck", ("stiffness", "neck")),
    ("wonky ankle", ("instability", "ankle")),
])
def test_slang_injury_types_resolve(text, expected):
    assert parse_injury_phrase(text) == expected


@pytest.mark.parametrize("text, location", [
    ("bum knee is sore", "knee"),
    ("my bum shoulder is clicking", "shoulder"),
])
def test_bum_as_adjective_is_not_a_glute_injury(text, location):
    assert canonicalize_locations(text) == {location: location}


@pytest.mark.parametrize("text", [
    "balls of my feet are sore",
    "junk volume too high",
    "drives me nuts",
])
def test_ambiguous_slang_does_not_add_groin(text):
    assert "groin" not in canonicalize_locations(text)


def test_negated_slang_is_ignored():
    assert canonicalize_locations("no pain in my dick") == {}


@pytest.mark.parametrize("word", [
    "tests", "tucked", "faint", "dodge", "fish", "bomb", "hello", "brief",
    "track", "bullet", "shoot", "decks", "ducks",
])
def test_ordinary_words_are_never_corrected_into_slang(word):
    assert correct_injury_spelling(word) == word


def test_slang_is_registered_in_the_parser_maps():
    for alias, canonical in SLANG_LOCATION_MAP.items():
        assert LOCATION_MAP[alias] == canonical
    for canonical, slang in SLANG_INJURY_SYNONYMS.items():
        assert set(slang) <= set(INJURY_SYNONYM_MAP[canonical])
