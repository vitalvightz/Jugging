"""Turn free-text injury notes into reviewable injury locations."""
from __future__ import annotations

import re
from functools import lru_cache

from rapidfuzz.distance import DamerauLevenshtein
from typing_extensions import TypedDict

from .injury_negation import remove_negated_phrases
from .injury_scoring import score_injury_phrase
from .injury_synonyms import LOCATION_MAP, split_injury_text


class InjuryNoteSuggestion(TypedDict):
    location: str
    side: str
    detail: str
    trigger: str | None
    injury_type: str | None


_TRIGGER = re.compile(
    r"\b(?:hurts?|painful|sore|pain)\s+(?:with|on|during|when|while|after)\s+(.+)$"
)


@lru_cache(maxsize=1)
def _spelling_candidates() -> dict[str, str]:
    return {word: location for word, location in LOCATION_MAP.items() if word.isalpha() and len(word) >= 5}


def _correct_location_words(text: str) -> str:
    candidates = _spelling_candidates()

    def correct(match: re.Match[str]) -> str:
        word = match[0]
        if word in LOCATION_MAP:
            return word
        nearby = [(term, location) for term, location in candidates.items()
                  if DamerauLevenshtein.distance(word, term, score_cutoff=1) == 1]
        return nearby[0][0] if len({location for _, location in nearby}) == 1 else word

    return re.sub(r"\b[a-z]{5,}\b", correct, text)


@lru_cache(maxsize=1)
def _location_pattern() -> re.Pattern[str]:
    # Longest registered phrase wins at each position.
    aliases = sorted(LOCATION_MAP, key=len, reverse=True)
    return re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, aliases)) + r")(?!\w)")


def _matched_locations(text: str) -> list[str]:
    return list(dict.fromkeys(
        LOCATION_MAP[match[0]] for match in _location_pattern().finditer(" ".join(text.lower().split()))
        if LOCATION_MAP[match[0]] != "unspecified"
    ))


def preview_injury_note(text: str) -> list[InjuryNoteSuggestion]:
    suggestions: dict[tuple[str, str], InjuryNoteSuggestion] = {}
    # A raw note cannot supply internal guided-card flags such as [red_flags:none].
    prose = re.sub(r"\[[a-z_]+:[^\]]*\]", " ", text, flags=re.IGNORECASE)
    for phrase in split_injury_text(prose):
        detail = remove_negated_phrases(phrase).strip()
        if not detail:
            continue
        locations = _matched_locations(detail)
        if not locations:
            locations = _matched_locations(_correct_location_words(detail))
        if not locations:
            continue
        scored = score_injury_phrase(detail)
        recognized_type = scored["triage_category"] or scored["injury_type"]
        injury_type = recognized_type if recognized_type != "unspecified" and len(locations) == 1 else None
        sides = set(re.findall(r"\b(left|right|both|bilateral)\b", detail))
        side = next(iter(sides)) if len(sides) == 1 else ""
        if side == "bilateral":
            side = "both"
        trigger_match = _TRIGGER.search(detail)
        trigger = trigger_match[1] if trigger_match else None
        for location in locations:
            key = (location, side)
            if key in suggestions:
                previous = suggestions[key]["detail"]
                if detail not in previous:
                    suggestions[key]["detail"] = f"{previous}; {detail}"
                if not suggestions[key]["trigger"]:
                    suggestions[key]["trigger"] = trigger
                if suggestions[key]["injury_type"] != injury_type:
                    suggestions[key]["injury_type"] = None
            else:
                suggestions[key] = {"location": location.replace("_", " "), "side": side, "detail": detail,
                                    "trigger": trigger, "injury_type": injury_type}
    return list(suggestions.values())
