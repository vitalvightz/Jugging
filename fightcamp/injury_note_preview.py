"""Turn free-text injury notes into reviewable injury locations."""
from __future__ import annotations

import re
from typing_extensions import TypedDict

from .injury_negation import remove_negated_phrases
from .injury_scoring import score_injury_phrase
from .injury_spelling import correct_injury_spelling
from .injury_location_registry import canonicalize_location_from_registry
from .injury_synonyms import LOCATION_MAP, canonicalize_locations, split_injury_text
from .injury_taxonomy import get_injury_rule


class InjuryNoteSuggestion(TypedDict):
    location: str
    area: str
    side: str
    detail: str
    trigger: str | None
    injury_type: str | None


_TRIGGER = re.compile(
    r"\b(?:hurts?|painful|sore|pain)\s+(?:with|on|during|when|while|after)\s+(.+)$"
)


def preview_injury_note(text: str) -> list[InjuryNoteSuggestion]:
    suggestions: dict[tuple[str, str, str | None], InjuryNoteSuggestion] = {}
    types: dict[tuple[str, str, str | None], set[str]] = {}
    # A raw note cannot supply internal guided-card flags such as [red_flags:none].
    prose = re.sub(r"\[[a-z_]+:[^\]]*\]", " ", text, flags=re.IGNORECASE)
    for phrase in split_injury_text(prose):
        # Typos are repaired before negation so "no shoudler pain" stays
        # negated; ``detail`` keeps the athlete's own wording for display.
        detail = remove_negated_phrases(phrase).strip()
        corrected = remove_negated_phrases(correct_injury_spelling(phrase)).strip()
        if not detail or not corrected:
            continue
        matches = canonicalize_locations(corrected)
        locations = {canonicalize_location_from_registry(location): alias.replace("_", " ")
                     for location, alias in matches.items()}
        scored = score_injury_phrase(corrected)
        recognized_type = scored["triage_category"] or scored["injury_type"]
        if not locations:
            default_location = get_injury_rule(recognized_type).get("default_location")
            if default_location:
                locations[default_location] = default_location
        if not locations:
            if recognized_type == "unspecified" or not recognized_type:
                continue
            locations[""] = ""
        # An anatomy-only report (e.g. ACL) is not an affirmative sprain.
        anatomy = " ".join(re.sub(r"\b(?:my|the|left|right|both|bilateral)\b", "", corrected).split())
        injury_type = (recognized_type if recognized_type != "unspecified" and len(locations) == 1
                       and (scored["triage_category"] or anatomy not in LOCATION_MAP) else None)
        sides = set(re.findall(r"\b(left|right|both|bilateral)\b", corrected))
        side = next(iter(sides)) if len(sides) == 1 and len(locations) == 1 and "" not in locations else ""
        if side == "bilateral":
            side = "both"
        trigger_match = _TRIGGER.search(corrected)
        trigger = trigger_match[1] if trigger_match else None
        for location, area in locations.items():
            if location is None or (not location and not injury_type):
                continue
            key = (location, side, injury_type if not location else None)
            if injury_type:
                types.setdefault(key, set()).add(injury_type)
            known_types = types.get(key, set())
            resolved_type = next(iter(known_types)) if len(known_types) == 1 else None
            if key in suggestions:
                previous = suggestions[key]["detail"]
                if detail not in previous:
                    suggestions[key]["detail"] = f"{previous}; {detail}"
                if not suggestions[key]["trigger"]:
                    suggestions[key]["trigger"] = trigger
                suggestions[key]["injury_type"] = resolved_type
                if suggestions[key]["area"] == suggestions[key]["location"] and area:
                    suggestions[key]["area"] = area
            else:
                suggestions[key] = {"location": ("glutes" if location == "glute" else location.replace("_", " ")),
                                    "area": area, "side": side, "detail": detail, "trigger": trigger, "injury_type": resolved_type}
    return list(suggestions.values())
