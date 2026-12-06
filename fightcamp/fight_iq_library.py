"""Validated, phase-independent Fight IQ selection for Today's Watch."""

from __future__ import annotations

from functools import lru_cache
from itertools import permutations, zip_longest
from typing import Annotated, Literal, Protocol, Sequence, TypeVar

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from .config import DATA_DIR
from .tactical_watch_library import SPORT_OWNERSHIP_TOKENS, STYLE_FAMILIES, TacticalStyleSelection

BankText = Annotated[str, StringConstraints(pattern=r"\S")]
Difficulty = Literal["foundational", "intermediate", "advanced"]
_SUITABLE_TIERS: dict[Difficulty, tuple[Difficulty, ...]] = {
    "foundational": ("foundational", "intermediate"),
    "intermediate": ("intermediate", "foundational"),
    "advanced": ("advanced", "intermediate", "foundational"),
}
_DIFFICULTY_BY_MATURITY: dict[str, Difficulty] = {
    "developing_amateur": "intermediate",
    "experienced_amateur": "intermediate",
    "early_pro": "intermediate",
    "developing_pro": "advanced",
    "established_pro": "advanced",
}
_ANSWER_ORDERS = tuple(permutations(range(3)))


class _HasDifficulty(Protocol):
    difficulty: Difficulty


WatchCard = TypeVar("WatchCard", bound=_HasDifficulty)


def difficulty_rotation(cards: Sequence[WatchCard], style: TacticalStyleSelection) -> list[WatchCard]:
    preferred = _DIFFICULTY_BY_MATURITY.get(style.competitive_maturity, "foundational")
    # Interleave suitable tiers, starting with the athlete's preferred tier.
    tiers = [
        [card for card in cards if card.difficulty == difficulty]
        for difficulty in _SUITABLE_TIERS[preferred]
    ]
    return [card for group in zip_longest(*tiers) for card in group if card is not None]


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

    @model_validator(mode="after")
    def validate_question(self) -> FightIQQuestion:
        if self.sport not in SPORT_OWNERSHIP_TOKENS:
            raise ValueError(f"Unknown Fight IQ sport: {self.sport}")
        if self.style not in STYLE_FAMILIES:
            raise ValueError(f"Unknown Fight IQ style: {self.style}")
        if len({option.strip().casefold() for option in self.options}) != 3:
            raise ValueError(f"Fight IQ options must be distinct: {self.key}")
        return self


class FightIQBank(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    questions: tuple[FightIQQuestion, ...]

    @model_validator(mode="after")
    def validate_keys(self) -> FightIQBank:
        seen = set()
        for question in self.questions:
            if question.key in seen:
                raise ValueError(f"Duplicate Fight IQ key: {question.key}")
            seen.add(question.key)
        return self


@lru_cache(maxsize=1)
def load_fight_iq_bank() -> FightIQBank:
    return FightIQBank.model_validate_json((DATA_DIR / "fight_iq_bank.json").read_bytes())


def fight_iq_rotation(style: TacticalStyleSelection) -> list[FightIQQuestion]:
    """Every question suited to this athlete, in the order the Watch rotates them."""
    matching = [
        question for question in load_fight_iq_bank().questions
        if (question.sport == style.sport and question.style == style)
        or (question.sport == "cross_sport" and question.style in (style, "generic"))
    ]
    return difficulty_rotation(matching, style)


def with_answer_orders(
    questions: Sequence[FightIQQuestion],
) -> list[tuple[FightIQQuestion, tuple[int, int, int]]]:
    """Pair each question with a fixed answer order, so the right answer moves."""
    return [
        (question, _ANSWER_ORDERS[position % len(_ANSWER_ORDERS)])
        for position, question in enumerate(questions)
    ]


def fight_iq_practice_set(
    style: TacticalStyleSelection,
) -> list[tuple[FightIQQuestion, tuple[int, int, int]]]:
    """The full rotation for open practice, each with a fixed answer order."""
    return with_answer_orders(fight_iq_rotation(style))


def select_fight_iq(
    style: TacticalStyleSelection, turn: int,
) -> tuple[FightIQQuestion, tuple[int, int, int]] | None:
    rotation = fight_iq_rotation(style)
    if not rotation:
        return None
    cycle, position = divmod(turn, len(rotation))
    return rotation[position], _ANSWER_ORDERS[(cycle + position) % len(_ANSWER_ORDERS)]
