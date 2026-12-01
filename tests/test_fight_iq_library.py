import json
from datetime import date, timedelta

import pytest
from pydantic import ValidationError

from api.services.today_service import _daily_tactical_study
from fightcamp.config import DATA_DIR
from fightcamp.fight_iq_library import FightIQBank, load_fight_iq_bank, select_fight_iq
from fightcamp.tactical_watch_library import extract_tactical_style


QUIZ_DAY = date(2026, 6, 23)


@pytest.mark.parametrize("invalid", [
    {"options": ["One", "Two"]},
    {"options": ["One", "Two", "Three", "Four"]},
    {"options": ["One", "Two", " one "]},
    {"correct_index": -1},
    {"correct_index": 3},
    {"correct_index": True},
    {"correct_index": "1"},
    {"source_ids": ["missing_source"]},
    {"question": "  "},
    {"difficulty": "expert"},
    {"sport": "unknown"},
    {"style": "unknown"},
    {"phase": "GPP"},
])
def test_bank_rejects_invalid_questions(invalid):
    bank = json.loads((DATA_DIR / "fight_iq_bank.json").read_bytes())
    bank["questions"][0].update(invalid)
    with pytest.raises(ValidationError):
        FightIQBank.model_validate_json(json.dumps(bank))


def test_bank_validates_unique_keys():
    bank = json.loads((DATA_DIR / "fight_iq_bank.json").read_bytes())
    assert len(load_fight_iq_bank().questions) >= 60
    bank["questions"].append(bank["questions"][0])
    with pytest.raises(ValidationError, match="Duplicate Fight IQ key"):
        FightIQBank.model_validate_json(json.dumps(bank))


@pytest.mark.parametrize(("style", "audited_indices"), [
    ("distance_striker", (
        1, 1, 0, 0, 1, 2, 1, 1, 2, 0, 2, 1, 2, 1, 0,
        1, 0, 2, 0, 2, 0, 2, 1, 0, 0, 2, 0, 1, 2, 2,
    )),
    ("counter_striker", (
        1, 0, 2, 1, 0, 1, 0, 2, 2, 0, 2, 1, 0, 0, 2,
        1, 0, 2, 2, 1, 0, 0, 2, 1, 2, 1, 2, 1, 1, 0,
    )),
])
def test_boxing_answer_indices_match_manual_content_audit(style, audited_indices):
    by_key = {question.key: question for question in load_fight_iq_bank().questions}
    for number, expected_index in enumerate(audited_indices, start=1):
        key = f"boxing.{style}.{number:03d}"
        assert by_key[key].correct_index == expected_index, key


@pytest.mark.parametrize(("label", "style", "maturity", "difficulty", "suitable"), [
    ("Out Boxer", "distance_striker", "", "foundational", {"foundational", "intermediate"}),
    ("Counter Puncher", "counter_striker", "novice_amateur", "foundational", {"foundational", "intermediate"}),
    ("Out Boxer", "distance_striker", "experienced_amateur", "intermediate", {"foundational", "intermediate"}),
    ("Counter Puncher", "counter_striker", "established_pro", "advanced", {"foundational", "intermediate", "advanced"}),
])
def test_rotation_filters_and_exhausts_the_difficulty_pool(label, style, maturity, difficulty, suitable):
    athlete = extract_tactical_style({"sport": " Boxing ", "style": label, "competitive_maturity": maturity})
    eligible = {
        q.key for q in load_fight_iq_bank().questions
        if q.difficulty in suitable and (
            (q.sport, q.style) == ("boxing", style)
            or (q.sport == "cross_sport" and q.style in (style, "generic"))
        )
    }
    cycle_start = date.fromordinal(2 * len(eligible))
    assert select_fight_iq(athlete, cycle_start)[0].difficulty == difficulty
    assert select_fight_iq(athlete, cycle_start + timedelta(days=2))[0].difficulty != difficulty
    seen = set()
    correct_positions = set()
    for turn in range(len(eligible)):
        day = QUIZ_DAY + timedelta(days=2 * turn)
        question, order = select_fight_iq(athlete, day)
        assert (question, order) == select_fight_iq(athlete, day)
        assert select_fight_iq(athlete, day + timedelta(days=1)) is None
        assert question.key not in seen
        assert sorted(order) == [0, 1, 2]
        correct_positions.add(order.index(question.correct_index))
        seen.add(question.key)
    assert seen == eligible
    assert correct_positions == {0, 1, 2}
    assert select_fight_iq(athlete, QUIZ_DAY + timedelta(days=2 * len(eligible)))[0].key in seen


def test_today_returns_the_same_question_across_phases_with_index_remapped():
    model = {"sport": "boxing", "tactical_style": "counter puncher", "competitive_maturity": "developing_pro"}
    plan = {"planning_brief": {"athlete_model": model}}
    question, _ = select_fight_iq(extract_tactical_style(model), QUIZ_DAY)
    watch = _daily_tactical_study(plan, QUIZ_DAY.isoformat(), "GPP")
    assert watch.fight_iq.key == question.key
    assert watch.fight_iq.options[watch.fight_iq.correct_index] == question.options[question.correct_index]
    assert watch == _daily_tactical_study(plan, QUIZ_DAY.isoformat(), "TAPER")
    briefing = _daily_tactical_study(plan, (QUIZ_DAY + timedelta(days=1)).isoformat(), "SPP")
    assert briefing.fight_iq is None and briefing.instructions


@pytest.mark.parametrize(("sport", "style"), [("boxing", "brawler"), ("kickboxing", "distance striker")])
def test_uncovered_sport_or_style_gets_a_briefing_on_quiz_day(sport, style, monkeypatch):
    bank = load_fight_iq_bank()
    distance_only = bank.model_copy(update={
        "questions": tuple(q for q in bank.questions if q.sport == "boxing" and q.style == "distance_striker"),
    })
    monkeypatch.setattr("fightcamp.fight_iq_library.load_fight_iq_bank", lambda: distance_only)
    plan = {"planning_brief": {"athlete_model": {"sport": sport, "tactical_style": style}}}
    watch = _daily_tactical_study(plan, QUIZ_DAY.isoformat(), "GPP")
    assert watch.fight_iq is None and watch.instructions


def test_unavailable_bank_leaves_the_briefing_available(monkeypatch):
    def unavailable():
        raise FileNotFoundError("Fight IQ bank")

    monkeypatch.setattr("fightcamp.fight_iq_library.load_fight_iq_bank", unavailable)
    plan = {"planning_brief": {"athlete_model": {"sport": "boxing", "tactical_style": "counter striker"}}}
    watch = _daily_tactical_study(plan, QUIZ_DAY.isoformat(), "GPP")
    assert watch.fight_iq is None and watch.instructions


def test_cross_sport_questions_extend_eligible_pool_without_leaking_other_sports(monkeypatch):
    bank = load_fight_iq_bank()
    boxing = next(q for q in bank.questions if q.style == "distance_striker" and q.difficulty == "foundational")
    universal = boxing.model_copy(update={"key": "cross_sport.generic.001", "sport": "cross_sport", "style": "generic"})
    shared_style = boxing.model_copy(update={"key": "cross_sport.distance_striker.001", "sport": "cross_sport"})
    other_sport = boxing.model_copy(update={"key": "mma.distance_striker.001", "sport": "mma"})
    fixture = FightIQBank.model_validate_json(FightIQBank(
        questions=(boxing, universal, shared_style, other_sport),
    ).model_dump_json())
    monkeypatch.setattr("fightcamp.fight_iq_library.load_fight_iq_bank", lambda: fixture)

    for sport, style, expected in [
        ("boxing", "distance striker", {boxing.key, universal.key, shared_style.key}),
        ("mma", "distance striker", {other_sport.key, universal.key, shared_style.key}),
        ("kickboxing", "counter striker", {universal.key}),
    ]:
        athlete = extract_tactical_style({"sport": sport, "tactical_style": style})
        assert {
            select_fight_iq(athlete, QUIZ_DAY + timedelta(days=2 * turn))[0].key
            for turn in range(len(expected))
        } == expected
