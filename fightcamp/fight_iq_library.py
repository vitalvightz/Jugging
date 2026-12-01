"""Validated, phase-independent Fight IQ selection for Today's Watch."""

from __future__ import annotations

from datetime import date
from functools import lru_cache
from itertools import permutations
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, StringConstraints, model_validator

from .config import DATA_DIR
from .tactical_watch_library import SPORT_OWNERSHIP_TOKENS, STYLE_FAMILIES, TacticalStyleSelection

BankText = Annotated[str, StringConstraints(pattern=r"\S")]
Difficulty = Literal["foundational", "intermediate", "advanced"]
_DIFFICULTY_ORDER = ("foundational", "intermediate", "advanced")
_DIFFICULTY_BY_MATURITY: dict[str, Difficulty] = {
    "developing_amateur": "intermediate",
    "experienced_amateur": "intermediate",
    "early_pro": "intermediate",
    "developing_pro": "advanced",
    "established_pro": "advanced",
}
_ANSWER_ORDERS = tuple(permutations(range(3)))


class FightIQQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    key: BankText
    sport: BankText
    style: BankText
    category: BankText
    difficulty: Difficulty
    title: BankText
    question: BankText
    options: tuple[BankText, BankText, BankText]
    correct_index: Annotated[int, Field(ge=0, le=2)]
    explanation: BankText
    takeaway: BankText
    # Some entries in the supplied bank have no source IDs.
    source_ids: tuple[BankText, ...]

    @model_validator(mode="after")
    def validate_question(self) -> FightIQQuestion:
        if self.sport not in SPORT_OWNERSHIP_TOKENS or self.sport == "cross_sport":
            raise ValueError(f"Unknown Fight IQ sport: {self.sport}")
        if self.style not in STYLE_FAMILIES:
            raise ValueError(f"Unknown Fight IQ style: {self.style}")
        if len({option.strip().casefold() for option in self.options}) != 3:
            raise ValueError(f"Fight IQ options must be distinct: {self.key}")
        return self


class FightIQBank(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    sources: dict[BankText, HttpUrl]
    questions: tuple[FightIQQuestion, ...]

    @model_validator(mode="after")
    def validate_registry(self) -> FightIQBank:
        seen = set()
        for question in self.questions:
            if question.key in seen:
                raise ValueError(f"Duplicate Fight IQ key: {question.key}")
            if not self.sources.keys() >= set(question.source_ids):
                raise ValueError(f"Unknown Fight IQ source: {question.key}")
            seen.add(question.key)
        return self


@lru_cache(maxsize=1)
def load_fight_iq_bank() -> FightIQBank:
    return FightIQBank.model_validate_json((DATA_DIR / "fight_iq_bank.json").read_bytes())


def select_fight_iq(
    style: TacticalStyleSelection, training_day: date,
) -> tuple[FightIQQuestion, tuple[int, int, int]] | None:
    turn, briefing = divmod(training_day.toordinal(), 2)
    if briefing:
        return None

    preferred = _DIFFICULTY_BY_MATURITY.get(style.competitive_maturity, "foundational")
    matching = [
        question for question in load_fight_iq_bank().questions
        if question.sport == style.sport and question.style == style
    ]
    # Use the closest available tier at or below experience. A calendar-based
    # cycle shows every question in that pool before repeating, across plans.
    for difficulty in reversed(_DIFFICULTY_ORDER[:_DIFFICULTY_ORDER.index(preferred) + 1]):
        eligible = [question for question in matching if question.difficulty == difficulty]
        if eligible:
            cycle, position = divmod(turn, len(eligible))
            return eligible[position], _ANSWER_ORDERS[(cycle + position) % len(_ANSWER_ORDERS)]
    return None
