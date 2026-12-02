"""Open Fight IQ practice (/fight-iq), available to every signed-in athlete."""

from datetime import date

from fightcamp.fight_iq_library import fight_iq_practice_set, fight_iq_rotation, select_fight_iq
from fightcamp.tactical_watch_library import extract_tactical_style
from tests.support import _build_client
from tests.test_today_service import ATHLETE, PLAN, _monday_rest_tuesday_training_brief, _store_with_plan
from api.services.today_service import build_fight_iq_practice


def test_every_signed_in_athlete_can_practise():
    client, _, _ = _build_client()
    response = client.get("/api/fight-iq", headers={"Authorization": "Bearer athlete-token"})
    assert response.status_code == 200
    assert response.json()["questions"]


def test_signed_out_requests_are_refused():
    client, _, _ = _build_client()
    assert client.get("/api/fight-iq").status_code == 401


def test_practice_is_the_athletes_watch_rotation():
    store = _store_with_plan()
    brief = _monday_rest_tuesday_training_brief()
    brief["athlete_model"] = {"sport": "boxing", "tactical_style": "distance striker"}
    store.plans[PLAN]["planning_brief"] = brief

    practice = build_fight_iq_practice(store, athlete_id=ATHLETE, athlete_timezone="")

    style = extract_tactical_style(brief["athlete_model"])
    assert practice.scope == "style"
    assert [q.key for q in practice.questions] == [q.key for q in fight_iq_rotation(style)]
    assert [q.category for q in practice.questions] == [q.category for q in fight_iq_rotation(style)]
    for served, (question, _) in zip(practice.questions, fight_iq_practice_set(style)):
        assert served.options[served.correct_index] == question.options[question.correct_index]


def test_athletes_without_a_sport_or_style_still_get_questions():
    store = _store_with_plan()
    store.plans[PLAN]["planning_brief"] = {}
    practice = build_fight_iq_practice(store, athlete_id=ATHLETE, athlete_timezone="", tactical_style=[])
    assert practice.questions
    # The bank's universal questions cover them; otherwise fall back to the whole bank.
    if practice.scope == "style":
        assert all(question.key.startswith("cross_sport.") for question in practice.questions)
    else:
        assert practice.scope == "all"


def test_the_watch_rotation_is_unchanged():
    style = extract_tactical_style({"sport": "boxing", "tactical_style": "distance striker"})
    rotation = fight_iq_rotation(style)
    day = date(2026, 6, 23)
    question, _ = select_fight_iq(style, day)
    assert question == rotation[(day.toordinal() // 2) % len(rotation)]
    assert select_fight_iq(style, date(2026, 6, 22)) is None


def test_a_plan_without_a_style_uses_the_profile_style():
    store = _store_with_plan()
    brief = _monday_rest_tuesday_training_brief()
    brief["athlete_model"] = {"sport": "boxing"}
    store.plans[PLAN]["planning_brief"] = brief
    practice = build_fight_iq_practice(store, athlete_id=ATHLETE, athlete_timezone="", tactical_style=["distance striker"])
    style = extract_tactical_style({"sport": "boxing", "tactical_style": "distance striker"})
    assert [q.key for q in practice.questions] == [q.key for q in fight_iq_rotation(style)]


def test_an_uncovered_style_falls_back_to_its_sport(monkeypatch):
    import fightcamp.fight_iq_library as library

    monkeypatch.setattr(library, "fight_iq_practice_set", lambda style: [])
    store = _store_with_plan()
    brief = _monday_rest_tuesday_training_brief()
    brief["athlete_model"] = {"sport": "boxing", "tactical_style": "distance striker"}
    store.plans[PLAN]["planning_brief"] = brief
    practice = build_fight_iq_practice(store, athlete_id=ATHLETE, athlete_timezone="")
    assert practice.scope == "sport"
    assert practice.questions and all(q.key.startswith("boxing.") for q in practice.questions)


def test_with_no_sport_and_no_covered_style_the_whole_bank_is_served(monkeypatch):
    import fightcamp.fight_iq_library as library

    monkeypatch.setattr(library, "fight_iq_practice_set", lambda style: [])
    store = _store_with_plan()
    store.plans[PLAN]["planning_brief"] = {}
    practice = build_fight_iq_practice(store, athlete_id=ATHLETE, athlete_timezone="")
    assert practice.scope == "all"
    assert len(practice.questions) == len(library.load_fight_iq_bank().questions)
