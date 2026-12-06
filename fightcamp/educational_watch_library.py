"""Bank for the two educational formats in Today's Watch."""

from functools import lru_cache
from typing import Literal

from pydantic import BaseModel, ConfigDict, model_validator

from .config import DATA_DIR
from .fight_iq_library import BankText, Difficulty, difficulty_rotation
from .sports import normalize_sport
from .tactical_watch_library import TacticalStyleSelection

EducationalFormat = Literal["myth_or_fact", "did_you_know"]


class EducationalCard(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    key: BankText
    sport: BankText
    difficulty: Difficulty
    statement: BankText
    explanation: BankText


class MythOrFactCard(EducationalCard):
    answer: Literal["Myth", "Fact"]


class EducationalWatchBank(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    myth_or_fact: tuple[MythOrFactCard, ...]
    did_you_know: tuple[EducationalCard, ...]

    @model_validator(mode="after")
    def validate_keys(self) -> "EducationalWatchBank":
        cards = (*self.myth_or_fact, *self.did_you_know)
        if len({card.key for card in cards}) != len(cards):
            raise ValueError("Duplicate educational Watch card key")
        return self


@lru_cache(maxsize=1)
def load_educational_watch_bank() -> EducationalWatchBank:
    return EducationalWatchBank.model_validate_json((DATA_DIR / "unlxck_educational_cards.json").read_bytes())


def select_educational_card(
    style: TacticalStyleSelection, format: EducationalFormat, turn: int,
) -> EducationalCard | None:
    cards = getattr(load_educational_watch_bank(), format)
    sport = normalize_sport(style.sport)
    rotation = difficulty_rotation([card for card in cards if card.sport in (sport, "cross_sport")], style)
    return rotation[turn % len(rotation)] if rotation else None
