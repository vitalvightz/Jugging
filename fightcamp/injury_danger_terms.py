from __future__ import annotations

import re
from functools import lru_cache
from typing import TypedDict


class DangerRoute(TypedDict):
    category: str
    route: str
    reason: str


DANGER_TERM_ROUTES: dict[str, DangerRoute] = {
    "out of socket": {"category": "dislocation", "route": "restricted_rehab_only", "reason": "possible dislocation signal"},
    "popped out": {"category": "dislocation", "route": "restricted_rehab_only", "reason": "possible dislocation/subluxation signal"},
    "joint separation": {"category": "dislocation", "route": "restricted_rehab_only", "reason": "possible joint separation signal"},
    "dislocated": {"category": "dislocation", "route": "restricted_rehab_only", "reason": "dislocation signal"},
    "subluxation": {"category": "dislocation", "route": "restricted_rehab_only", "reason": "subluxation signal"},
    "cannot bear weight": {"category": "functional_red_flag", "route": "restricted_rehab_only", "reason": "loss of weight-bearing ability"},
    "can't bear weight": {"category": "functional_red_flag", "route": "restricted_rehab_only", "reason": "loss of weight-bearing ability"},
    "cant bear weight": {"category": "functional_red_flag", "route": "restricted_rehab_only", "reason": "loss of weight-bearing ability"},
    "unable to bear weight": {"category": "functional_red_flag", "route": "restricted_rehab_only", "reason": "loss of weight-bearing ability"},
    "not able to bear weight": {"category": "functional_red_flag", "route": "restricted_rehab_only", "reason": "loss of weight-bearing ability"},
    "unable to walk": {"category": "functional_red_flag", "route": "restricted_rehab_only", "reason": "major functional loss"},
    "can't walk": {"category": "functional_red_flag", "route": "restricted_rehab_only", "reason": "major functional loss"},
    "cant walk": {"category": "functional_red_flag", "route": "restricted_rehab_only", "reason": "major functional loss"},
    "giving way": {"category": "instability_event", "route": "restricted_rehab_only", "reason": "joint instability event"},
    "gave way": {"category": "instability_event", "route": "restricted_rehab_only", "reason": "joint instability event"},
    "buckled": {"category": "instability_event", "route": "restricted_rehab_only", "reason": "joint instability event"},
    "collapsed": {"category": "instability_event", "route": "restricted_rehab_only", "reason": "collapse event"},
    "collapse": {"category": "instability_event", "route": "restricted_rehab_only", "reason": "collapse event"},
    "snap": {"category": "structural_event", "route": "restricted_rehab_only", "reason": "possible structural injury signal"},
    "snapped": {"category": "structural_event", "route": "restricted_rehab_only", "reason": "possible structural injury signal"},
    "pop": {"category": "structural_event", "route": "restricted_rehab_only", "reason": "possible structural injury signal"},
    "popped": {"category": "structural_event", "route": "restricted_rehab_only", "reason": "possible structural injury signal"},
}

_BENIGN_SUPPRESSOR_PATTERNS = (
    r"\bno\s+pain\b",
    r"\bpainless\b",
    r"\bno\s+swelling\b",
    r"\bcan\s+walk\b",
    r"\bcan\s+still\s+walk\b",
    r"\bcan\s+bear\s+weight\b",
    r"\bable\s+to\s+bear\s+weight\b",
    r"\bsound\s+only\b",
    r"\bnoise\s+only\b",
)

# Current reported symptoms are execution gates, not concussion diagnoses.
_MEDICAL_SYMPTOM_PHRASES = {
    "worsening headache": ("worsening headache", "worsening headaches", "headache getting worse", "headache is getting worse", "headache worsening", "worse headache", "headaches getting worse", "headaches are getting worse", "headaches worsening"),
    "dizziness": ("dizziness", "dizzy", "lightheaded", "lightheadedness", "light headed", "light-headed"),
    "numbness": ("numbness", "numb", "loss of sensation"),
    "vision changes": ("vision changes", "vision change", "blurred vision", "blurry vision", "double vision", "loss of vision"),
    "neck pain": ("neck pain", "pain in neck", "pain in my neck", "neck hurts", "painful neck"),
    "neurological symptoms": ("neurological symptoms", "neurologic symptoms"),
}
MEDICAL_SYMPTOM_PHRASES = tuple(phrase for aliases in _MEDICAL_SYMPTOM_PHRASES.values() for phrase in aliases)


@lru_cache(maxsize=512)
def reported_medical_symptoms(text: str) -> tuple[str, ...]:
    """Affirmatively reported symptoms; training-impact labels cannot clear them."""
    from .injury_negation import remove_negated_phrases, register_negation_targets
    from .injury_spelling import correct_injury_spelling
    from .normalization import phrase_in_text

    register_negation_targets(MEDICAL_SYMPTOM_PHRASES)
    # Repair typos before negation: "tngling" is reported, "no tngling" is not.
    cleaned = remove_negated_phrases(correct_injury_spelling(str(text or ""))).lower()
    return tuple(label for label, aliases in _MEDICAL_SYMPTOM_PHRASES.items()
                 if any(phrase_in_text(cleaned, phrase) for phrase in aliases))


def detect_danger_term_routes(text: str) -> list[dict[str, str]]:
    cleaned = " ".join(str(text or "").lower().split())
    if not cleaned:
        return []

    benign_noise = any(re.search(p, cleaned) for p in _BENIGN_SUPPRESSOR_PATTERNS)
    found: list[dict[str, str]] = []
    for phrase, route in DANGER_TERM_ROUTES.items():
        if not re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", cleaned):
            continue
        if benign_noise and route["category"] in {"structural_event", "instability_event"}:
            continue
        found.append({"term": phrase, **route})
    return found
