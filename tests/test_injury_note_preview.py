import pytest

from fightcamp import injury_synonyms
from fightcamp.injury_note_preview import preview_injury_note


@pytest.mark.parametrize("disable_spacy", ["0", "1"])
def test_note_preview_handles_typos_negation_and_multiple_areas(monkeypatch, disable_spacy):
    monkeypatch.setenv("UNLXCK_DISABLE_SPACY", disable_spacy)
    monkeypatch.setattr(injury_synonyms, "_NLP_INITIALIZED", False)
    monkeypatch.setattr(injury_synonyms, "_NLP", None)
    assert preview_injury_note("Left shoudler hurts on bench, no swelling. Right ankle hurts on landing.") == [
        {"location": "shoulder", "side": "left", "detail": "left shoudler hurts on bench", "trigger": "bench"},
        {"location": "ankle", "side": "right", "detail": "right ankle hurts on landing", "trigger": "landing"},
    ]
    assert preview_injury_note("No left knee pain") == []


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
