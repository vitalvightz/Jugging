from collections import Counter
from datetime import date, timedelta

import pytest
from pydantic import ValidationError

from api.services.tactical_watch_video import TacticalVideoBank, load_tactical_video_bank
from api.services.today_service import _daily_watch_choices


def _plan(sport):
    return {"planning_brief": {"athlete_model": {"sport": sport, "tactical_style": "distance striker"}}}


def test_reviewed_video_bank_uses_ai_clip_bounds():
    lessons = load_tactical_video_bank().lessons
    counts = Counter(lesson.sport for lesson in lessons)
    assert counts == {"boxing": 12, "kickboxing": 10, "mma": 10}
    reviewed = {lesson.key: lesson for lesson in lessons}
    assert (reviewed["boxing-stance-1"].start_s, reviewed["boxing-stance-1"].end_s) == (20, 60)
    assert (reviewed["kickboxing-stance-8"].start_s, reviewed["kickboxing-stance-8"].end_s) == (92, 152)
    assert (reviewed["mma-stance-10"].start_s, reviewed["mma-stance-10"].end_s) == (137, 194)


def test_mma_single_leg_lesson_replaces_the_front_kick_lesson():
    lesson = next(lesson for lesson in load_tactical_video_bank().lessons if lesson.key == "mma-stance-3")
    assert lesson.video_id == "dnL-xybXBk4"
    assert (lesson.start_s, lesson.end_s) == (40, 85)
    assert lesson.title == "Jab into a single-leg takedown"
    assert "jab" in lesson.observe and "guard" in lesson.explanation
    assert lesson.mission and "drops lower" in lesson.mission


@pytest.mark.parametrize("sport", ["boxing", "kickboxing", "MMA"])
def test_today_film_slots_exhaust_the_sport_pool_and_match_home(sport):
    eligible = {lesson.key for lesson in load_tactical_video_bank().lessons if lesson.sport == sport.lower()}
    film_slots = []
    previous = None
    start = date(2026, 6, 21)
    for offset in range(4 * (len(eligible) + 1)):
        day = start + timedelta(days=offset)
        daily, activities = _daily_watch_choices(_plan(sport), day.isoformat(), "GPP")
        film = activities.tactical_watch
        assert film.video.sport == sport.lower()
        assert film.instructions and film.insight
        assert _daily_watch_choices(_plan(sport), day.isoformat(), "TAPER")[1].tactical_watch == film
        assert film.video.key != previous
        previous = film.video.key
        if day.toordinal() % 4 == 3:
            assert daily == film
            film_slots.append(film.video.key)
    assert set(film_slots[:-1]) == eligible
    assert film_slots[-1] == film_slots[0]


@pytest.mark.parametrize("change", [
    {"url": "https://example.com/watch?v=uTDuPumQWVQ"},
    {"start_s": -1},
    {"start_s": 21, "end_s": 35},
    {"start_s": 0, "end_s": 121},
])
def test_bad_video_rows_are_rejected(change):
    lesson = {**load_tactical_video_bank().lessons[0].model_dump(), **change}
    with pytest.raises(ValidationError):
        TacticalVideoBank.model_validate({"lessons": (lesson,)})


def test_film_is_text_only_without_a_matching_sport():
    daily, activities = _daily_watch_choices(_plan("BJJ"), "2026-06-24", "GPP")
    assert daily == activities.tactical_watch
    assert daily.video is None and daily.instructions and daily.insight


def test_unavailable_bank_keeps_the_text_film(monkeypatch):
    def unavailable():
        raise FileNotFoundError("Tactical Watch video bank")

    monkeypatch.setattr("api.services.tactical_watch_video.load_tactical_video_bank", unavailable)
    daily, activities = _daily_watch_choices(_plan("boxing"), "2026-06-24", "GPP")
    assert daily == activities.tactical_watch
    assert daily.video is None and daily.instructions and daily.insight
