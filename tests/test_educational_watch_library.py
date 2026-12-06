from datetime import date, timedelta

import pytest

from api.services.today_service import _daily_watch_choices
from fightcamp.educational_watch_library import load_educational_watch_bank, select_educational_card
from fightcamp.tactical_watch_library import extract_tactical_style


@pytest.mark.parametrize("kind", ["myth_or_fact", "did_you_know"])
@pytest.mark.parametrize(("sport", "bank_sport", "maturity", "tiers"), [
    ("boxing", "boxing", "novice_amateur", {"foundational", "intermediate"}),
    ("Brazilian Jiu-Jitsu", "bjj", "established_pro", {"foundational", "intermediate", "advanced"}),
    ("Greco-Roman Wrestling", "greco_roman_wrestling", "established_pro", {"foundational", "intermediate", "advanced"}),
])
def test_educational_rotation_exhausts_eligible_cards_before_repeating(kind, sport, bank_sport, maturity, tiers):
    cards = getattr(load_educational_watch_bank(), kind)
    assert len(cards) == 150
    expected = {card.key for card in cards if card.sport in {bank_sport, "cross_sport"} and card.difficulty in tiers}
    style = extract_tactical_style({"sport": sport, "competitive_maturity": maturity})
    start = 123
    selected = [select_educational_card(style, kind, start + turn).key for turn in range(len(expected))]
    assert set(selected) == expected
    assert select_educational_card(style, kind, start + len(expected)).key == selected[0]


def test_today_rotates_all_four_formats():
    plan = {"planning_brief": {"athlete_model": {"sport": "boxing", "tactical_style": "counter puncher"}}}
    start = date(2026, 6, 21)
    days = [(start + timedelta(days=offset)).isoformat() for offset in range(4)]
    selections = [_daily_watch_choices(plan, day, "GPP") for day in days]
    myth, fact, quiz, film = [daily for daily, _ in selections]
    assert myth.title == "Myth or Fact" and myth.education.answer in {"Myth", "Fact"}
    assert fact.title == "Did You Know" and fact.education.answer is None
    assert myth.insight and myth.education.explanation
    assert fact.insight and fact.education.explanation
    assert quiz.fight_iq and quiz.education is None
    assert film.instructions and film.education is None and film.fight_iq is None
    for _, activities in selections:
        assert activities.myth_or_fact == myth
        assert activities.did_you_know == fact
        assert activities.tactical_watch is not None
        assert activities.tactical_watch.fight_iq is None
    assert selections[-1][1].tactical_watch == film
    assert myth == _daily_watch_choices(plan, days[0], "TAPER")[0]
    assert fact == _daily_watch_choices(plan, days[1], "TAPER")[0]
