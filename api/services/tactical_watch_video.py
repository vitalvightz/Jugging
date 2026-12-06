"""Reviewed film lessons for Daily Watch."""

from __future__ import annotations

from functools import lru_cache
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from api.services.exercise_media import parse_youtube_video_id
from fightcamp.config import DATA_DIR
from fightcamp.sports import normalize_sport

LessonText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class TacticalVideoLesson(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    key: LessonText
    title: LessonText
    sport: LessonText
    category: LessonText
    url: LessonText
    start_s: int = Field(ge=0)
    end_s: int = Field(gt=0)
    observe: LessonText
    explanation: LessonText
    mission: LessonText | None = None

    @model_validator(mode="after")
    def validate_clip(self) -> TacticalVideoLesson:
        if not self.video_id:
            raise ValueError(f"Invalid YouTube video for {self.key}")
        if not 15 <= self.end_s - self.start_s <= 120:
            raise ValueError(f"Clip duration must be 15–120 seconds for {self.key}")
        if normalize_sport(self.sport) != self.sport:
            raise ValueError(f"Use a canonical sport for {self.key}")
        return self

    @property
    def video_id(self) -> str:
        return parse_youtube_video_id(self.url) or ""


class TacticalVideoBank(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    lessons: tuple[TacticalVideoLesson, ...]

    @model_validator(mode="after")
    def validate_keys(self) -> TacticalVideoBank:
        if len({lesson.key for lesson in self.lessons}) != len(self.lessons):
            raise ValueError("Duplicate Tactical Watch video key")
        return self


@lru_cache(maxsize=1)
def load_tactical_video_bank() -> TacticalVideoBank:
    return TacticalVideoBank.model_validate_json((DATA_DIR / "tactical_watch_videos.json").read_bytes())


def select_tactical_video(sport: str, day_index: int) -> TacticalVideoLesson | None:
    sport = normalize_sport(sport)
    eligible = [lesson for lesson in load_tactical_video_bank().lessons if lesson.sport == sport]
    return eligible[day_index % len(eligible)] if eligible else None
