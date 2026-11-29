"""Turn free-text injury notes into reviewable injury locations."""
from __future__ import annotations

import re
from functools import lru_cache

from rapidfuzz.distance import DamerauLevenshtein
from typing_extensions import TypedDict

from .injury_negation import remove_negated_phrases
from .injury_synonyms import LOCATION_MAP, canonicalize_location, split_injury_text


class InjuryNoteSuggestion(TypedDict):
    location: str
    side: str
    detail: str
    trigger: str | None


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


def preview_injury_note(text: str) -> list[InjuryNoteSuggestion]:
    suggestions: dict[tuple[str, str], InjuryNoteSuggestion] = {}
    # A raw note cannot supply internal guided-card flags such as [red_flags:none].
    prose = re.sub(r"\[[a-z_]+:[^\]]*\]", " ", text, flags=re.IGNORECASE)
    for phrase in split_injury_text(prose):
        detail = remove_negated_phrases(phrase).strip()
        if not detail:
            continue
        location = canonicalize_location(detail)
        if not location or location == "unspecified":
            corrected = _correct_location_words(detail)
            if corrected == detail:
                continue
            location = canonicalize_location(corrected)
        if not location or location == "unspecified":
            continue
        sides = set(re.findall(r"\b(left|right|both|bilateral)\b", detail))
        side = next(iter(sides)) if len(sides) == 1 else ""
        if side == "bilateral":
            side = "both"
        trigger_match = _TRIGGER.search(detail)
        trigger = trigger_match[1] if trigger_match else None
        key = (location, side)
        if key in suggestions:
            previous = suggestions[key]["detail"]
            if detail not in previous:
                suggestions[key]["detail"] = f"{previous}; {detail}"
            if not suggestions[key]["trigger"]:
                suggestions[key]["trigger"] = trigger
        else:
            suggestions[key] = {"location": location.replace("_", " "), "side": side, "detail": detail, "trigger": trigger}
    return list(suggestions.values())
