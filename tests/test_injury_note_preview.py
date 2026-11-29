import pytest

from fightcamp import injury_synonyms
from fightcamp.injury_note_preview import preview_injury_note


@pytest.mark.parametrize("disable_spacy", [pytest.param("0", marks=pytest.mark.spacy), "1"])
def test_note_preview_handles_typos_negation_and_multiple_areas(monkeypatch, disable_spacy):
    monkeypatch.setenv("UNLXCK_DISABLE_SPACY", disable_spacy)
    monkeypatch.setattr(injury_synonyms, "_NLP_INITIALIZED", False)
    monkeypatch.setattr(injury_synonyms, "_NLP", None)
    monkeypatch.setattr(injury_synonyms, "_MATCHERS_INITIALIZED", False)
    for name in ("INJURY_MATCHER", "LOCATION_MATCHER", "INJURY_MATCH_ID_TO_CANONICAL", "LOC_MATCH_ID_TO_CANONICAL"):
        monkeypatch.setattr(injury_synonyms, name, getattr(injury_synonyms, name))
    assert bool(injury_synonyms.get_nlp()) is (disable_spacy == "0")
    assert preview_injury_note("pain landing at an angle") == []
    assert preview_injury_note("feels sore when running") == []
    assert preview_injury_note("Left shoudler hurts on bench, no swelling. Right ankle hurts on landing.") == [
        {"location": "shoulder", "side": "left", "detail": "left shoudler hurts on bench", "trigger": "bench"},
        {"location": "ankle", "side": "right", "detail": "right ankle hurts on landing", "trigger": "landing"},
    ]
    assert preview_injury_note("No left knee pain") == []
    assert preview_injury_note("My right shoudler hurts")[0]["location"] == "shoulder"


def test_note_preview_leaves_unknown_laterality_for_review():
    assert preview_injury_note("Shoulder hurts") == [
        {"location": "shoulder", "side": "", "detail": "shoulder hurts", "trigger": None},
    ]
    assert preview_injury_note("Feeling good today") == []
    assert preview_injury_note("Left knee hurts [red_flags:none]")[0]["detail"] == "left knee hurts"


def test_note_preview_normalizes_colloquial_body_area():
    assert preview_injury_note("my arse") == [
        {"location": "glutes", "side": "", "detail": "my arse", "trigger": None},
    ]
