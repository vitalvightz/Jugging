"""Mid-clause strong negation ("left shoulder no numbness") negates only the
symptom span after the cue and keeps the affirmed location before it."""
import pytest

from api.contracts.readiness_message import (
    ReadinessCheckin,
    ReadinessContext,
    active_medical_hold_reasons,
    build_readiness_adjustment,
)
from fightcamp.injury_danger_terms import reported_medical_symptoms
from fightcamp.injury_negation import (
    _strip_embedded_negated_symptoms,
    _strip_negated_chunks_fallback,
    remove_negated_phrases,
)
from fightcamp.injury_triage import current_report_medical_hold_reasons


def _report(text):
    return {"status": "open", "body_area": text, "description": text}


@pytest.mark.parametrize("text, expected", [
    ("left shoulder no numbness", "left shoulder"),
    ("left shoulder no numbness i dont know why", "left shoulder i dont know why"),
    ("knee pain no swelling", "knee pain"),
    ("shoulder clicking no pain", "shoulder clicking"),
    ("neck pain no numbness or tingling", "neck pain"),
    ("elbow sore no elbow pain", "elbow sore"),
    ("wrist ache denies numbness", "wrist ache"),
])
def test_embedded_negated_symptom_span_is_removed(text, expected):
    assert _strip_embedded_negated_symptoms(text) == expected
    assert _strip_negated_chunks_fallback(text) == expected
    assert remove_negated_phrases(text).strip().lower() == expected


@pytest.mark.parametrize("text", [
    "knee no longer swollen",  # "no longer" is not a symptom negation
    "shoulder pain no idea why",
    "left shoulder numbness",
    "no",
])
def test_embedded_strip_leaves_non_symptom_cues_alone(text):
    assert _strip_embedded_negated_symptoms(text) == text


@pytest.mark.parametrize("text", [
    "left shoulder no numbness i dont know why",
    "left shoulder no numbness",
    "Left shoulder, no numbness",
    "neck stiff no numbness or tingling",
])
def test_mid_clause_denied_numbness_is_not_reported_or_held(text):
    assert reported_medical_symptoms(text) == ()
    assert current_report_medical_hold_reasons(_report(text)) == ()
    assert not active_medical_hold_reasons([dict(_report(text), severity="mild")])


def test_mid_clause_negation_keeps_affirmed_location_and_injury():
    assert "knee pain" in remove_negated_phrases("knee pain no swelling").lower()
    assert "left shoulder" in remove_negated_phrases("left shoulder no numbness").lower()


@pytest.mark.parametrize("text", [
    "no pain but numbness in hand",
    "left hand numbness no pain",
    "shoulder no pain, numbness in fingers",
])
def test_affirmed_numbness_alongside_negation_is_still_reported(text):
    assert reported_medical_symptoms(text) == ("numbness",)
    assert current_report_medical_hold_reasons(_report(text)) == ("numbness",)
    assert active_medical_hold_reasons([dict(_report(text), severity="mild")])


def _readiness_for(text):
    injury = {"id": "inj-1", "severity": "mild", **_report(text)}
    return build_readiness_adjustment(
        ReadinessCheckin(),
        ReadinessContext(today_session={"title": "Pads", "session_type": "technical", "effective_load": "moderate"},
                         open_injuries=[injury]),
    )


def test_readiness_does_not_stop_training_for_denied_mid_clause_numbness():
    adjustment = _readiness_for("left shoulder no numbness i dont know why")
    assert "includes numbness" not in adjustment.reason


def test_readiness_still_stops_training_for_affirmed_numbness():
    adjustment = _readiness_for("no pain but numbness in hand")
    assert adjustment.decision == "pull_back"
    assert "includes numbness" in adjustment.reason
