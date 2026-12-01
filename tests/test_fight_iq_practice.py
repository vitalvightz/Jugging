"""Open Fight IQ practice (/fight-iq): admins and the test allowlist only."""

from datetime import date

from fightcamp.fight_iq_library import fight_iq_practice_set, fight_iq_rotation, select_fight_iq
from fightcamp.tactical_watch_library import extract_tactical_style
from tests.support import _build_client
from tests.test_today_service import ATHLETE, PLAN, _monday_rest_tuesday_training_brief, _store_with_plan
from api.services.today_service import build_fight_iq_practice

ATHLETE_HEADERS = {"Authorization": "Bearer athlete-token"}
ADMIN_HEADERS = {"Authorization": "Bearer admin-token"}


def test_athletes_outside_the_test_group_are_refused(monkeypatch):
    monkeypatch.delenv("UNLXCK_FIGHT_IQ_EMAILS", raising=False)
    client, _, _ = _build_client()
    assert client.get("/api/me", headers=ATHLETE_HEADERS).json()["fight_iq_access"] is False
    assert client.get("/api/fight-iq", headers=ATHLETE_HEADERS).status_code == 403


def test_admins_have_access_without_the_allowlist(monkeypatch):
    monkeypatch.delenv("UNLXCK_FIGHT_IQ_EMAILS", raising=False)
    client, _, _ = _build_client()
    assert client.get("/api/me", headers=ADMIN_HEADERS).json()["fight_iq_access"] is True
    response = client.get("/api/fight-iq", headers=ADMIN_HEADERS)
    assert response.status_code == 200
    assert response.json()["questions"]


def test_allowlisted_athletes_have_access(monkeypatch):
    monkeypatch.setenv("UNLXCK_FIGHT_IQ_EMAILS", " someone@else.test , ARI@example.com ")
    client, _, _ = _build_client()
    assert client.get("/api/me", headers=ATHLETE_HEADERS).json()["fight_iq_access"] is True
    assert client.get("/api/fight-iq", headers=ATHLETE_HEADERS).status_code == 200


def test_practice_is_the_athletes_watch_rotation():
    store = _store_with_plan()
    brief = _monday_rest_tuesday_training_brief()
    brief["athlete_model"] = {"sport": "boxing", "tactical_style": "distance striker"}
    store.plans[PLAN]["planning_brief"] = brief

    practice = build_fight_iq_practice(store, athlete_id=ATHLETE, athlete_timezone="")

    style = extract_tactical_style(brief["athlete_model"])
    assert practice.scope == "style"
    assert [q.key for q in practice.questions] == [q.key for q in fight_iq_rotation(style)]
    for served, (question, _) in zip(practice.questions, fight_iq_practice_set(style)):
        assert served.options[served.correct_index] == question.options[question.correct_index]


def test_uncovered_styles_fall_back_to_the_whole_bank():
    store = _store_with_plan()
    store.plans[PLAN]["planning_brief"] = {}
    practice = build_fight_iq_practice(store, athlete_id=ATHLETE, athlete_timezone="", tactical_style=[])
    assert practice.scope in {"sport", "all"}
    assert practice.questions


def test_the_watch_rotation_is_unchanged():
    style = extract_tactical_style({"sport": "boxing", "tactical_style": "distance striker"})
    rotation = fight_iq_rotation(style)
    day = date(2026, 6, 23)
    turn = day.toordinal() // 2
    question, _ = select_fight_iq(style, day)
    assert question == rotation[turn % len(rotation)]
    assert select_fight_iq(style, date(2026, 6, 22)) is None
