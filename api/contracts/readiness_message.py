"""Context-aware Today readiness decision and message engine.

This module is intentionally pure: it does not read from Supabase and it never
mutates a saved plan. The Today service passes in the check-in, active-plan
context, current session, injuries, and recent history; the engine returns the
decision plus the athlete-facing adjustment message.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date
from functools import lru_cache
from typing import Any, Callable, Literal, Mapping, Sequence
from fightcamp.completed_workload import completed_workload

RecommendationDecision = Literal["train_as_planned", "modify", "pull_back"]
SessionRisk = Literal["low", "medium", "high", "unknown"]
# What the athlete is physically doing today, used only to frame the copy. The
# levers differ: a strength day is dosed in sets / load / reps-in-reserve, a
# combat or conditioning day in rounds / intensity. "mixed" (lifting AND combat
# or conditioning in one session) names BOTH levers, so the advice covers the
# whole session instead of addressing only half of it.
Modality = Literal["strength", "combat", "conditioning", "mixed", "unknown"]

_DECISION_RANK: dict[str, int] = {
    "train_as_planned": 0,
    "modify": 1,
    "pull_back": 2,
}

_SAFETY_FLAG_LABELS: dict[str, str] = {
    "sharp_pain": "sharp pain",
    "instability": "instability",
    "swelling": "swelling",
    "neurological_symptoms": "neurological symptoms",
    "illness_symptoms": "illness symptoms",
    "cannot_warm_into_movement": "inability to warm into movement",
    "worse_next_day_pain": "worse next-day pain",
}

_HIGH_RISK_TERMS = (
    "sprint",
    "sprinting",
    "plyo",
    "plyometric",
    "jump",
    "bound",
    "explosive",
    "ballistic",
    "heavy lower",
    "heavy squat",
    "deadlift",
    "heavy press",
    "loaded carry",
    "max effort",
    "max-effort",
    "max load",
    "1rm",
    "hard conditioning",
    "hiit",
    "hard spar",
    "sparring",
    "live work",
    "live round",
    "live spar",
    "clinch",
    "wrestl",
    "grappl",
    "takedown",
    "sprawl",
    # Impact striking on the bag is high-consequence work for an injured athlete;
    # the engine's own pull-back copy already names "hard bag work" as the thing to
    # remove, so it must classify as high, not fall through to medium.
    "bag work",
    "bagwork",
    "heavy bag",
    "hard bag",
    "bag round",
    "competition",
)

_LOW_RISK_TERMS = (
    "mobility",
    "rehab",
    "easy aerobic",
    "aerobic bike",
    "bike",
    "recovery",
    "flush",
    "breathing",
    "rest",
    "off",
)

_MEDIUM_RISK_TERMS = (
    "accessory",
    "accessories",
    "moderate strength",
    "strength",
    "technical",
    "skill",
    "pad",
    "pads",
    "mitt",
    "drill",
)

_WARNING_SOURCE_LABELS: dict[str, str] = {
    "poor_sleep": "poor sleep",
    "poor_sleep_3_day_streak": "poor sleep for 3 days",
    "flat_body": "flat body",
    "flat_body_3_day_streak": "flat body for 3 days",
    "manageable_pain": "manageable pain",
    "pain_3_day_streak": "pain for 3 days",
    "pain_worsening_trend": "worsening pain",
    "recent_hard_load_plus_poor_today": "a heavy recent training load",
    "repeated_poor_readiness": "repeated poor check-ins",
    "tracked_injury_high_risk_session": "an active injury",
    "recent_hard_session": "a recent hard session",
    "taper_poor_readiness": "the taper phase",
    "reintegration_poor_readiness": "the return phase",
    "fight_week": "fight week",
}


@dataclass(frozen=True)
class ReadinessCheckin:
    sleep: str = "good"
    body: str = "normal"
    pain: str = "none"
    phase: str = "GPP"
    active_injury: str = "none"
    previous_session: str = "none"
    sharp_pain: bool = False
    instability: bool = False
    swelling: bool = False
    neurological_symptoms: bool = False
    illness_symptoms: bool = False
    cannot_warm_into_movement: bool = False
    worse_next_day_pain: bool = False


@dataclass(frozen=True)
class ReadinessContext:
    training_day: str = ""
    phase: str = ""
    today_session: Mapping[str, Any] | None = None
    active_plan: Mapping[str, Any] | None = None
    intake: Mapping[str, Any] | None = None
    athlete_profile: Mapping[str, Any] | None = None
    open_injuries: Sequence[Mapping[str, Any]] = field(default_factory=tuple)
    recent_checkins: Sequence[Mapping[str, Any]] = field(default_factory=tuple)
    recent_sessions: Sequence[Mapping[str, Any]] = field(default_factory=tuple)
    # The latest athlete-local day with a rocked/dropped sparring report.
    last_head_impact_day: str | None = None


@dataclass(frozen=True)
class ReadinessAdjustment:
    decision: RecommendationDecision
    title: str
    reason: str
    action: str
    safety: str = ""
    triggers: tuple[str, ...] = ()
    session_risk: SessionRisk = "unknown"

    @property
    def message(self) -> str:
        return "\n".join(line for line in (self.title, self.reason, self.action, self.safety) if line)


@dataclass(frozen=True)
class _SoftWarningState:
    """What fired, split by the part it plays in the decision.

    ``signals`` are reactive: something about the athlete's readiness, injuries
    or recent load changed. They alone set the decision.

    ``modifiers`` are camp context: fight week, taper, the return phase. They
    change how cautious that decision should be and nothing else. Counting them
    as signals is what made one poor night's sleep in taper read as three
    warning signs and pull the athlete off combat work entirely, while the same
    check-in in GPP only reduced the session.
    """

    triggers: tuple[str, ...]
    signals: tuple[str, ...]
    modifiers: tuple[str, ...]


def _clean(value: Any) -> str:
    return str(value or "").strip()


def _normalize_phase(value: Any) -> str:
    phase = _clean(value).upper().replace(" ", "_")
    if phase in {"GPP", "SPP", "TAPER", "REINTEGRATION"}:
        return phase
    for candidate in ("REINTEGRATION", "TAPER", "SPP", "GPP"):
        if candidate in phase:
            return candidate
    return "GPP"


def _more_conservative(current: RecommendationDecision, candidate: RecommendationDecision) -> RecommendationDecision:
    return current if _DECISION_RANK[current] >= _DECISION_RANK[candidate] else candidate


def _session_text(session: Mapping[str, Any] | None) -> str:
    if not session:
        return ""
    parts: list[str] = []
    for key in (
        "title",
        "label",
        "session_type",
        "status",
        "objective",
        "coach_note",
        "reason",
        "primary_focus",
        "emphasis",
        "effective_load",
        "coach_led_contact",
    ):
        value = session.get(key)
        if value:
            parts.append(_clean(value))
    blocks = session.get("blocks")
    if isinstance(blocks, Sequence) and not isinstance(blocks, (str, bytes)):
        for block in blocks:
            if isinstance(block, Mapping):
                parts.extend(_clean(block.get(key)) for key in ("title", "type", "focus", "name"))
    return " ".join(part for part in parts if part).lower()


def classify_session_risk(session: Mapping[str, Any] | None) -> SessionRisk:
    text = _session_text(session)
    if not text:
        return "unknown"
    if any(term in text for term in _HIGH_RISK_TERMS):
        return "high"
    if any(term in text for term in _LOW_RISK_TERMS):
        return "low"
    if any(term in text for term in _MEDIUM_RISK_TERMS):
        return "medium"
    return "medium"


# Modality is read from the STRUCTURED session tag the plan generator already
# stamps on every session (SessionType in api/structured_plan_models.py) — not by
# scanning the title text — so it is exact and never trips on a substring. Only the
# axis that changes the copy matters: strength is dosed in sets / load / reps in
# reserve, everything else in rounds / intensity.
_MODALITY_BY_SESSION_TYPE: dict[str, Modality] = {
    # Canonical SessionType values.
    "strength_power": "strength",
    "conditioning": "conditioning",
    "skill": "combat",
    "sparring": "combat",
    "fight_or_match": "combat",
    "mixed": "mixed",
    # Loose aliases upstream also accepts (see _SESSION_TYPE_ALIASES in
    # api/structured_plan_generation.py) — mapped here too so a value that has not
    # been normalised yet still classifies.
    "strength": "strength",
    "power": "strength",
    "strength_and_conditioning": "strength",
    "s&c": "strength",
    "cardio": "conditioning",
    "spar": "combat",
    "fight": "combat",
    "match": "combat",
    "technical": "combat",
    # primer / recovery / rehab / rest carry no framing signal and fall through to
    # the block-level types below.
}

# Block types (BlockType in api/structured_plan_models.py), consulted only when the
# session tag is missing or ambiguous ("mixed"/"primer"/…): the blocks still say
# what the athlete is actually doing.
_STRENGTH_BLOCK_TYPES = frozenset({"strength", "strength_speed", "plyometric_power", "accessory"})
_COMBAT_BLOCK_TYPES = frozenset({"sparring", "skill"})
_CONDITIONING_BLOCK_TYPES = frozenset({"conditioning"})


def _modality_from_blocks(session: Mapping[str, Any]) -> Modality | None:
    """Derive modality from the session's structured block types, or ``None`` when
    no block carries a recognised type."""
    blocks = session.get("blocks")
    if not isinstance(blocks, Sequence) or isinstance(blocks, (str, bytes)):
        return None
    strength = combat = conditioning = False
    for block in blocks:
        if not isinstance(block, Mapping):
            continue
        # Real plan data names this field "block_type" (SessionBlock in
        # api/structured_plan_models.py, persisted by structured_plan_generation);
        # "type" is only tolerated for hand-built / legacy session dicts.
        btype = _clean(block.get("block_type") or block.get("type")).lower()
        if btype in _STRENGTH_BLOCK_TYPES:
            strength = True
        elif btype in _COMBAT_BLOCK_TYPES:
            combat = True
        elif btype in _CONDITIONING_BLOCK_TYPES:
            conditioning = True
    if strength and not combat and not conditioning:
        return "strength"
    if strength:
        return "mixed"
    if combat:
        return "combat"
    if conditioning:
        return "conditioning"
    return None


def classify_session_modality(session: Mapping[str, Any] | None) -> Modality:
    """Coarse modality for copy framing only (never for safety gating).

    Reads the structured ``session_type`` tag the plan generator stamps on every
    session; falls back to the block types when the tag is absent or ambiguous
    (e.g. "mixed"/"primer"). Returns "unknown" when the session carries no
    structured type at all (legacy / headline-only cards), in which case the copy
    keeps its combat-framed default.
    """
    if not isinstance(session, Mapping) or not session:
        return "unknown"
    mapped = _MODALITY_BY_SESSION_TYPE.get(_clean(session.get("session_type")).lower())
    # A concrete tag is final. "mixed" is deliberately NOT final: its blocks may
    # reveal a single-modality session (e.g. all-strength), so consult them and
    # settle for "mixed" only when the blocks add nothing more specific.
    if mapped is not None and mapped != "mixed":
        return mapped
    return _modality_from_blocks(session) or mapped or "unknown"


# Distinctive labels/roles for the plan's low-cost "filler" support inserts
# (fightcamp/gap_fill_inserts.py): tactical/mental cue work, breathing & sleep
# resets, and mobility/rehab touches. These carry no meaningful physical stress,
# so an injury must not hard-block them — a neck injury cannot stop you writing a
# mental cue, and mobility/rehab is exactly what an injury STOP prescribes. The
# terms are deliberately specific (insert labels, not bare "mobility") so a real
# loaded session that merely mentions mobility in a warm-up is never misread.
_SUPPORT_SESSION_TERMS = (
    "cue card",
    "fight cue",
    "self-review",
    "self review",
    "tactical watch",
    "visualization",
    "visualisation",
    "mental rehearsal",
    "mindset",
    "breathing reset",
    "recovery reset",
    "sleep downshift",
    "downshift mobility",
    "mobility/rehab",
    "mobility rehab",
    "rehab reset",
    "movement quality",
    "restorative",
)
# Structured support-insert categories emitted by _build_insert_role.
_SUPPORT_INSERT_CATEGORIES = frozenset(
    {"tactical", "mental", "recovery", "mobility", "movement_quality"}
)

# Region-aware safe-filler gate -------------------------------------------------
# A support / filler session is normally exempt from injury blocks (see
# _safe_filler_adjustment). But a low-stress session can still include a filler or
# primer that mechanically LOADS the injured region — e.g. a fight-week freshness
# day that carries an explosive Band Row primer while the shoulder is bruised. In
# that case the blanket "safe to do around your {injury}" claim is wrong. These
# maps let the gate detect the conflict from whatever signal the Today session
# carries: the structured mechanical_load_regions the fillers now emit, the bank
# items' mechanical_risk_tags, and — as a fallback — the movement wording in the
# session's labels/blocks. Region keys match
# fightcamp.injury_exclusion_rules.INJURY_REGION_KEYWORDS.
_MECH_TAG_REGIONS: dict[str, tuple[str, ...]] = {
    "mech_upper_pull": ("shoulder", "upper_back", "elbow"),
    "mech_horizontal_pull": ("shoulder", "upper_back", "elbow"),
    "mech_vertical_pull_heavy": ("shoulder", "upper_back", "elbow"),
    "mech_upper_press": ("shoulder", "chest", "elbow"),
    "mech_horizontal_push": ("shoulder", "chest", "elbow"),
    "mech_shoulder_overhead": ("shoulder",),
    "mech_overhead_dynamic": ("shoulder",),
    "mech_overhead_static": ("shoulder",),
    "mech_grip_support": ("wrist", "hand", "forearm", "elbow"),
    "mech_grip_intensive": ("wrist", "hand", "forearm"),
    "mech_grip_static": ("wrist", "hand", "forearm"),
    "mech_hinge_eccentric": ("hamstring", "lower_back"),
    "mech_squat_deep": ("knee", "hip"),
    "mech_landing_impact": ("ankle", "knee", "calf", "achilles", "foot"),
    "mech_reactive_rebound": ("ankle", "calf", "achilles", "foot"),
    "mech_max_velocity": ("hamstring", "calf", "achilles"),
    "mech_acceleration": ("hamstring", "calf", "achilles"),
    "mech_change_of_direction": ("ankle", "knee", "groin"),
    "mech_deceleration": ("knee", "quad", "ankle"),
}

# Movement wording that loads each region, matched against the session's labels /
# block names. Scoped to the vocabulary that actually appears in fillers, primers,
# and late-camp touches so a warm-up mention never over-triggers.
_REGION_LOAD_KEYWORDS: dict[str, tuple[str, ...]] = {
    "shoulder": (
        "row", "pull-up", "pull up", "pullup", "pulldown", "chin-up", "chin up",
        "face pull", "band pull", "scap", "press", "overhead", "shadow", "punch",
        "jab", "cross", "hook", "throw", "raise", "snatch",
    ),
    "upper_back": ("row", "pull-up", "pull up", "pullup", "pulldown", "face pull", "scap", "carry"),
    "elbow": ("row", "pull-up", "pull up", "chin-up", "curl", "press", "punch", "extension", "throw"),
    "wrist": ("row", "pull-up", "grip", "hang", "punch", "press", "push-up", "push up", "carry", "throw"),
    "hand": ("grip", "hang", "punch", "carry"),
    "forearm": ("row", "grip", "hang", "curl", "carry"),
    "chest": ("press", "push-up", "push up", "punch", "fly", "dip", "throw", "shadow"),
    "hip": ("squat", "lunge", "hinge", "step-up", "shuffle", "footwork", "sprint", "jog"),
    "groin": ("lunge", "lateral", "shuffle", "cossack", "adductor", "skater"),
    "hamstring": ("hinge", "deadlift", "rdl", "sprint", "jog", "run", "bound"),
    "quad": ("squat", "lunge", "step-up", "sprint", "jog", "jump"),
    "knee": ("squat", "lunge", "jump", "sprint", "jog", "run", "shuffle", "footwork", "skip"),
    "shin": ("jump", "skip", "sprint", "jog", "run", "bound", "footwork"),
    "calf": ("skip", "jump", "sprint", "jog", "run", "bound", "footwork", "calf raise"),
    "achilles": ("skip", "jump", "sprint", "jog", "run", "bound"),
    "ankle": ("skip", "jump", "sprint", "jog", "run", "shuffle", "footwork", "pivot", "lateral"),
    "foot": ("skip", "jump", "sprint", "jog", "run", "footwork", "pivot"),
    "toe": ("skip", "jump", "sprint", "bound"),
}


def is_support_session(session: Mapping[str, Any] | None) -> bool:
    """True for a low-cost support / filler session (mental cue work, breathing or
    sleep reset, mobility/rehab touch) that carries no meaningful physical stress.

    Prefers the authoritative structured signals the plan attaches to a support
    insert (``category``/``stress_class``/``governance.meaningful_stress``/
    ``support_insert_category``) and falls back to the distinctive athlete-facing
    labels that always survive to the Today card. Structured cognitive block types
    may discuss combat without performing it. Actual load/contact metadata and
    high-risk physical work still veto a generic structured "support" flag.
    """
    if not isinstance(session, Mapping) or not session:
        return False
    if session.get("prescription_source") == "athlete":
        # An athlete-authored label is not evidence of verified low-load work.
        return False

    blocks = session.get("blocks") or []
    if any(isinstance(block, Mapping) and _clean(block.get("block_type")).lower() == "mindset"
           and not _is_non_physical_mapping(block) for block in blocks):
        # A loaded/contact mindset entry cannot fall back to its watch title.
        return False

    # Safety-first: build the session text up front and let obvious high-risk
    # wording VETO a support classification before any structured signal is
    # accepted. A mislabeled ``stress_class: support`` / ``meaningful_stress: False``
    # flag on a hard session (sparring, heavy squat, ...) must never open the injury
    # exemption — the injury hold has to win when the copy says hard work.
    text = _session_text(session)
    if text and any(term in text for term in _HIGH_RISK_TERMS):
        return False

    if (blocks and all(isinstance(block, Mapping) and _is_non_physical_mapping(block) for block in blocks)
            and not session.get("coach_led_contact")
            and not _session_has_contact({**session, "blocks": []})
            and not session.get("mechanical_load_regions")):
        return True

    # Structured support-insert signals are the primary positive detector.
    for key in ("category", "session_type", "status"):
        if _clean(session.get(key)).lower() == "support_insert":
            return True
    if _clean(session.get("stress_class")).lower() == "support":
        return True
    governance = session.get("governance")
    if isinstance(governance, Mapping) and governance.get("meaningful_stress") is False:
        return True
    if _clean(session.get("support_insert_category")).lower() in _SUPPORT_INSERT_CATEGORIES:
        return True

    # Fall back to the distinctive athlete-facing filler labels.
    if not text:
        return False
    return any(term in text for term in _SUPPORT_SESSION_TERMS)


def _active_safety_flags(checkin: ReadinessCheckin) -> tuple[str, ...]:
    return tuple(flag for flag in _SAFETY_FLAG_LABELS if bool(getattr(checkin, flag, False)))


def _row_training_day(row: Mapping[str, Any]) -> str:
    return _clean(row.get("training_day") or row.get("checkin_date"))


def _row_value(row: Mapping[str, Any], key: str) -> str:
    return _clean(row.get(key)).lower()


# Accumulated check-in signals (streaks, worsening trends, repeated-poor counts) and
# the "recent hard session" fatigue signal must only be built from RECENT history —
# otherwise sporadic check-ins/sessions weeks apart inflate a "3-day streak" or
# "recent hard load" that never happened. These windows bound how far back a prior
# day may sit relative to today.
_CHECKIN_RECENCY_WINDOW_DAYS = 3
_SESSION_RECENCY_WINDOW_DAYS = 4


def _parse_iso_day(value: Any) -> date | None:
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(_clean(value)[:10])
    except ValueError:
        return None


def _days_before(training_day: str | date, row_day: str | date) -> int | None:
    """Whole days ``row_day`` sits before ``training_day`` (0 = same day), or None
    when either date is missing/unparseable."""
    today = _parse_iso_day(training_day)
    prior = _parse_iso_day(row_day)
    if today is None or prior is None:
        return None
    return (today - prior).days


def _row_is_poor_readiness(row: Mapping[str, Any]) -> bool:
    state = _clean(row.get("recommendation_state") or row.get("decision")).lower()
    if state in {"modify", "pull_back"}:
        return True
    if _clean(row.get("sleep")).lower() == "poor":
        return True
    if _clean(row.get("body")).lower() == "flat":
        return True
    if _clean(row.get("pain")).lower() in {"manageable", "high"}:
        return True
    if _clean(row.get("active_injury")).lower() == "worse":
        return True
    return any(bool(row.get(flag)) for flag in _SAFETY_FLAG_LABELS)


def _current_is_poor_readiness(checkin: ReadinessCheckin) -> bool:
    return (
        checkin.sleep == "poor"
        or checkin.body == "flat"
        or checkin.pain in {"manageable", "high"}
        or checkin.active_injury == "worse"
        or bool(_active_safety_flags(checkin))
    )


def _prior_unique_checkins(context: ReadinessContext, *, limit: int = 2) -> tuple[Mapping[str, Any], ...]:
    """The most recent distinct prior check-in days (newest first), bounded to the
    recent window so a streak/trend can never be assembled from days weeks apart.

    When today's date is unparseable the window is not applied (there is nothing to
    measure proximity against), preserving the prior best-effort behaviour.
    """
    training_day = _clean(context.training_day)
    windowed = _parse_iso_day(training_day) is not None
    rows: list[Mapping[str, Any]] = []
    prior_days_seen: set[str] = set()
    for row in context.recent_checkins:
        day = _row_training_day(row)
        if not day:
            continue
        if training_day and day == training_day:
            continue
        if day in prior_days_seen:
            continue
        if windowed:
            delta = _days_before(training_day, day)
            if delta is None or not (1 <= delta <= _CHECKIN_RECENCY_WINDOW_DAYS):
                continue
        prior_days_seen.add(day)
        rows.append(row)
        if len(rows) >= limit:
            break
    return tuple(rows)


def _recent_poor_readiness_count(checkin: ReadinessCheckin, context: ReadinessContext) -> int:
    count = 1 if _current_is_poor_readiness(checkin) else 0
    for row in _prior_unique_checkins(context):
        if _row_is_poor_readiness(row):
            count += 1
    return count


def _three_day_streak(
    checkin_value: str,
    prior_rows: Sequence[Mapping[str, Any]],
    key: str,
    allowed_values: set[str],
    *,
    training_day: str | date,
) -> bool:
    if checkin_value not in allowed_values or len(prior_rows) < 2:
        return False
    today = _parse_iso_day(training_day)
    if today is not None:
        prior_deltas = {
            _days_before(today, _row_training_day(row))
            for row in prior_rows[:2]
        }
        if prior_deltas != {1, 2}:
            return False
    return all(_row_value(row, key) in allowed_values for row in prior_rows[:2])


_PAIN_ORDER = {
    "none": 0,
    "manageable": 1,
    "high": 2,
}


def _pain_worsening_trend(checkin: ReadinessCheckin, prior_rows: Sequence[Mapping[str, Any]]) -> bool:
    if checkin.pain not in _PAIN_ORDER or len(prior_rows) < 2:
        return False
    yesterday, day_before = prior_rows[:2]
    pain_values = [
        _PAIN_ORDER.get(_row_value(day_before, "pain"), 0),
        _PAIN_ORDER.get(_row_value(yesterday, "pain"), 0),
        _PAIN_ORDER[checkin.pain],
    ]
    return (
        pain_values[-1] > 0
        and pain_values[1] > 0
        and pain_values[-1] > pain_values[0]
        and pain_values == sorted(pain_values)
    )


def _recent_hard_session_count(context: ReadinessContext) -> int:
    return completed_workload(context.recent_sessions, context.training_day,
        days=_SESSION_RECENCY_WINDOW_DAYS + 1)["demanding_sessions"]


def _intake_athlete(context: ReadinessContext) -> Mapping[str, Any]:
    intake = context.intake or {}
    athlete = intake.get("athlete") if isinstance(intake, Mapping) else None
    return athlete if isinstance(athlete, Mapping) else {}


def _sport_tokens(context: ReadinessContext) -> set[str]:
    values: list[Any] = []
    athlete = _intake_athlete(context)
    for val in (athlete.get("technical_style"), athlete.get("tactical_style")):
        if isinstance(val, str):
            values.append(val)
        elif isinstance(val, Sequence):
            values.extend(val)
    plan = context.active_plan or {}
    plan_tech = plan.get("technical_style")
    if isinstance(plan_tech, str):
        values.append(plan_tech)
    elif isinstance(plan_tech, Sequence):
        values.extend(plan_tech)
    text = " ".join(_clean(value).lower() for value in values if value)
    tokens = {part for part in text.replace("/", " ").replace(",", " ").replace("-", " ").split() if part}
    if "muay" in tokens or "thai" in tokens:
        tokens.add("muay_thai")
    if "jiu" in tokens or "jitsu" in tokens:
        tokens.add("bjj")
    return tokens


def _is_combat_contact_sport(context: ReadinessContext) -> bool:
    return bool(_sport_tokens(context) & {"boxing", "mma", "kickboxing", "muay_thai", "wrestling", "judo", "bjj"})


def _days_until_fight(context: ReadinessContext, training_day: str) -> int | None:
    fight_date = _clean((context.active_plan or {}).get("fight_date") or (context.intake or {}).get("fight_date"))
    if not fight_date or not training_day:
        return None
    try:
        return (date.fromisoformat(fight_date[:10]) - date.fromisoformat(training_day[:10])).days
    except ValueError:
        return None


def _is_fight_week(context: ReadinessContext) -> bool:
    days_until_fight = _days_until_fight(context, context.training_day)
    return days_until_fight is not None and 0 <= days_until_fight <= 7


def _with_context_triggers(*triggers: str, session_risk: SessionRisk, phase: str, contact_sport: bool) -> tuple[str, ...]:
    values = [trigger for trigger in triggers if trigger]
    if session_risk != "unknown":
        values.append(f"session_risk_{session_risk}")
    values.append(f"phase_{phase.lower()}")
    if contact_sport:
        values.append("contact_sport")
    return tuple(dict.fromkeys(values))

# ---------------------------------------------------------------------------
# Surface (skin) injuries
#
# A blister, graze, abrasion or stable covered cut is integumentary, not
# musculoskeletal. It is a hygiene / friction constraint, so it must not reduce
# the session, suppress recovery, or trigger rehab. The classification itself is
# NOT decided here: it comes from the canonical
# ``fightcamp.injury_registry.classify_surface_injury`` so the Today engine, the
# check-in contract and the camp-plan gates all route from one source of truth.
# What this module owns is the *session* half of the question — whether today's
# planned work actually exposes the wound.
# ---------------------------------------------------------------------------

_ACTIVE_FLAG_STATUSES = frozenset({"open", "monitoring"})

# Safety checks are recorded in the same trigger list the decision already
# persists, under a reserved prefix, so no new storage or migration is needed and
# the record can never drift from the decision. They are STRUCTURED
# (``safety_check:<code>:<result>``) precisely so no surface has to read prose to
# find out that a blister was checked and changed nothing.
SAFETY_CHECK_PREFIX = "safety_check:"

SafetyCheckResult = Literal[
    "no_session_change",
    "local_protection_only",
    "no_contact",
    "direct_impact_removed",
    "multiple_restrictions",
    "medical_review",
]

SurfaceExposureCode = Literal[
    "contact_exposure",
    "direct_impact_exposure",
    "friction_exposure",
]
SurfaceRestrictionCode = Literal[
    "remove_contact",
    "remove_direct_impact",
    "protect_or_replace_friction",
]

SURFACE_EXPOSURE_PREFIX = "surface_exposure:"
SURFACE_RESTRICTION_PREFIX = "surface_restriction:"


@dataclass(frozen=True)
class SurfaceSessionExposure:
    """Independent ways today's work can expose a surface injury."""

    contact_exposure: bool = False
    direct_impact_exposure: bool = False
    friction_exposure: bool = False
    contact_targets: tuple[str, ...] = ()
    direct_impact_targets: tuple[str, ...] = ()
    friction_targets: tuple[str, ...] = ()

    @property
    def codes(self) -> tuple[SurfaceExposureCode, ...]:
        return tuple(
            code
            for code in (
                "contact_exposure",
                "direct_impact_exposure",
                "friction_exposure",
            )
            if getattr(self, code)
        )

    def targets_for(self, code: SurfaceRestrictionCode) -> tuple[str, ...]:
        return {
            "remove_contact": self.contact_targets,
            "remove_direct_impact": self.direct_impact_targets,
            "protect_or_replace_friction": self.friction_targets,
        }[code]


def _safety_check_code(code: str, result: str) -> str:
    return f"{SAFETY_CHECK_PREFIX}{code}:{result}"


# Surface classes the surface evaluator routes itself (contact restriction /
# local protection), as opposed to the ones that escalate.
_SURFACE_ROUTED_CLASSES = frozenset(
    {"stable_surface", "surface_local_restriction", "surface_no_contact"}
)


def _injury_label_of(injury: Mapping[str, Any]) -> str:
    label = _clean(injury.get("label"))
    if label:
        return label
    from api.contracts.injury_checkin import build_injury_label

    return build_injury_label(injury.get("body_area"), injury.get("description"))


def _surface_assessment(injury: Mapping[str, Any]):
    """Canonical surface assessment for one stored injury flag.

    The taxonomy type is resolved first (structured fields, then the shared
    deterministic scorer over the stored text) and handed to the registry, so the
    classifier never has to parse athlete prose itself.
    """
    from fightcamp.injury_registry import classify_surface_injury

    return classify_surface_injury(injury, injury_type=_resolved_injury_type(injury))


def _surface_answers_assessment(injury: Mapping[str, Any]):
    """Surface assessment from the structured wound answers alone.

    ``classify_surface_injury`` short-circuits a severe wound straight to medical
    review, which is correct as a class but loses WHY — and once the surface
    severity floor has raised the wound to severe itself, that short-circuit
    would be reading back the system's own output instead of the answers.
    Reclassifying with a neutral severity recovers the answer-driven verdict.
    """
    from fightcamp.injury_registry import classify_surface_injury

    return classify_surface_injury(
        {**injury, "severity": "mild"}, injury_type=_resolved_injury_type(injury)
    )


def surface_wound_medical_review(injury: Mapping[str, Any]) -> str | None:
    """The wound's own reason for needing medical review, or ``None``.

    Answer-driven and severity-independent: infection signs, uncontrolled
    bleeding, drainage or a red flag on the wound itself. This is what makes the
    wound pathway ("Get this checked", keep it clean and covered, keep contact
    off it) own a wound that the surface severity floor has raised to severe,
    instead of it disappearing into the generic severe-injury stop. A wound that
    is severe only because the athlete said so carries no such reason and keeps
    the existing severe routing.
    """
    if not isinstance(injury, Mapping):
        return None
    assessment = _surface_answers_assessment(injury)
    if not assessment.is_surface or not assessment.needs_medical_review:
        return None
    return assessment.reason


def _surface_pathway_owns(injury: Mapping[str, Any]) -> bool:
    """True when the surface evaluator — not the generic injury gates — decides.

    Either the wound routes itself (contact restriction / local protection), or
    its answers put it in medical review, which is its own stronger pathway.
    """
    assessment = _surface_assessment(injury)
    if not assessment.is_surface:
        return False
    if assessment.classification in _SURFACE_ROUTED_CLASSES:
        return True
    return surface_wound_medical_review(injury) is not None


def classify_injury_surface(injury: Mapping[str, Any]) -> str:
    """Public canonical surface class for one injury flag.

    The single entry point other layers (the Today service, the command view,
    the UI payload) use, so nobody re-implements the classification.
    """
    if not isinstance(injury, Mapping):
        return "non_surface"
    return _surface_assessment(injury).classification


def restricts_training(injury: Mapping[str, Any]) -> bool:
    """False only for a triage-cleared "Not limiting me" report.

    Such an injury stays visible (awareness and re-injury warnings) but must not
    change Today's loading, exactly as generation drops it after triage. Wounds
    stay with the surface pathway and medical evidence always restricts.
    """
    from fightcamp.injury_awareness import is_awareness_only

    return not (isinstance(injury, Mapping) and is_awareness_only(dict(injury))
                and classify_injury_surface(injury) == "non_surface")


def _active_open_injuries(context: ReadinessContext) -> list[Mapping[str, Any]]:
    return [
        injury
        for injury in context.open_injuries
        if _clean(injury.get("status")).lower() in _ACTIVE_FLAG_STATUSES
    ]


def active_medical_hold_reasons(injuries: Sequence[Mapping[str, Any]]) -> tuple[str, ...]:
    from fightcamp.injury_triage import current_report_medical_hold_reasons

    return tuple(sorted({reason for injury in injuries for reason in current_report_medical_hold_reasons(injury)}))


def _has_load_relevant_injury(checkin: ReadinessCheckin, context: ReadinessContext) -> bool:
    """True when a genuinely load-relevant injury is being tracked.

    Load-relevant means neurological, structural, load-sensitive, or any other
    explicitly non-surface injury. A stable blister or graze is a skin constraint
    and must never read as "an active injury" against a hard session.
    """
    from .clinician_clearance import clinician_clears_baseline

    active = _active_open_injuries(context)
    if active:
        return any(not _surface_assessment(injury).is_surface
                   and not clinician_clears_baseline(injury, contact=_session_has_contact(context.today_session))
                   for injury in active)
    # No structured injury data to classify: fall back to the check-in's own
    # declaration so existing behaviour is unchanged for athletes with no flags.
    return checkin.active_injury == "stable"


def _load_relevant_injury_ids(context: ReadinessContext) -> tuple[str, ...]:
    """Stable IDs for tracked injuries that contribute to load decisions."""
    from .clinician_clearance import clinician_clears_baseline

    return tuple(
        flag_id
        for injury in _active_open_injuries(context)
        if not _surface_assessment(injury).is_surface
        if not clinician_clears_baseline(injury, contact=_session_has_contact(context.today_session))
        if (flag_id := _clean(injury.get("id")))
    )


def _all_active_injuries_are_routable_surface(context: ReadinessContext) -> bool:
    """True when EVERY active injury is a surface injury the surface evaluator owns.

    Used to keep a blanket "my injury is worse" answer from stopping all training
    when the only thing being tracked is skin. A wound in medical review counts:
    it is not waved through, it is routed to the review pathway below, which is
    itself a pull-back. Excluding it only meant the blanket answer beat the
    wound-specific guidance to the decision.
    """
    active = _active_open_injuries(context)
    if not active:
        return False
    return all(_surface_pathway_owns(injury) for injury in active)


def _surface_medical_review(context: ReadinessContext) -> tuple[str, str, str] | None:
    """A surface wound whose own answers need the safety/review pathway.

    Severity is not the gate — the wound answers are. The surface severity floor
    raises an infected or draining wound to severe itself, so gating on severity
    would hand the wound straight back to the generic severe-injury stop and lose
    the guidance ("Get this checked", keep it clean and covered) that the answers
    were collected for. A wound that is severe for some other reason has no
    answer-driven review reason and keeps the existing severe routing.
    """
    for injury in _active_open_injuries(context):
        reason = surface_wound_medical_review(injury)
        if reason is not None:
            return (
                _injury_label_of(injury),
                reason,
                _clean(injury.get("id")),
            )
    return None


# Session exposure. A surface injury only changes training when today's work
# actually reaches that wound: contact/impact, grappling and clinch, or repeated
# friction over its body region. Exposure is therefore evaluated per injury and
# per executable block; it is never inherited from another injury or from an
# unrelated block elsewhere in the session.
_CONTACT_SESSION_TYPES = frozenset(
    {"sparring", "spar", "hard_spar", "fight_or_match", "fight", "match", "contact"}
)
_CONTACT_BLOCK_TYPES = frozenset({"sparring", "contact"})
_CONTACT_EXPOSURE_TAGS = frozenset(
    {"contact", "hard_contact", "head_impact", "striking_contact", "live_rounds"}
)
_DIRECT_IMPACT_SESSION_TYPES = frozenset({"impact"})
_DIRECT_IMPACT_BLOCK_TYPES = frozenset({"impact"})
_DIRECT_IMPACT_EXPOSURE_TAGS = frozenset(
    {"impact", "high_impact_plyo", "landing_stress_high"}
)
_FRICTION_EXPOSURE_TAGS = frozenset(
    {"friction", "repeated_friction", "mat_friction", "equipment_friction"}
)
_CONTACT_TAG_FIELDS = (
    "tags",
    "training_tags",
    "exposure_tags",
    "session_tags",
    "mechanical_risk_tags",
)
_NEGATIVE_EXPOSURE_VALUES = frozenset({"none", "no", "false", "0", "off", "nil"})
_CONTACT_FREE_VALUES = frozenset(
    {"no_contact", "non_contact", "contact_free", "zero_contact", "without_contact"}
)
_CONTACT_LEVEL_VALUES = frozenset({"controlled", "cooperative", "full", "live", "sparring"})
_NO_IMPACT_VALUES = frozenset(
    {
        "low",
        "light",
        "minimal",
        "low_impact",
        "no_impact",
        "non_impact",
        "impact_free",
        "zero_impact",
        "without_impact",
    }
)
_NO_FRICTION_VALUES = frozenset(
    {
        "no_friction",
        "non_friction",
        "friction_free",
        "zero_friction",
        "without_friction",
        "low",
        "light",
        "minimal",
    }
)
_CONTACT_EXPOSURE_TERMS = (
    "spar",
    "clinch",
    "wrestl",
    "grappl",
    "takedown",
    "sprawl",
    "live round",
    "live work",
    "contact",
    "competition",
)
_DIRECT_IMPACT_EXPOSURE_TERMS = (
    "impact drill",
    "impact block",
    "impact work",
    "repeated impact",
    "plyo",
    "plyometric",
    "landing",
    "depth jump",
    "bag work",
    "bagwork",
    "heavy bag",
    "hard bag",
    "bag round",
)
# Prose that says a session is explicitly WITHOUT contact/impact. Checked before
# the positive terms, because "no contact" contains "contact" and a plain
# substring search reads a contact-free session as a contact one.
_CONTACT_NEGATION_PREFIXES = ("no ", "non-", "non ", "zero ", "without ", "avoid ", "skip ")
_CONTACT_NEGATION_SUFFIXES = ("-free", " free")
# Repeated rubbing over a covered area: enough to lift a dressing or rub a
# blister open, without assuming every contact or impact session creates it.
_FRICTION_EXPOSURE_TERMS = (
    "bag work",
    "bagwork",
    "heavy bag",
    "hard bag",
    "bag round",
    "pad",
    "mitt",
    "skip",
    "rope",
    "sprint",
    "run",
    "roadwork",
    "footwork",
    "loaded carry",
    "grip",
    "kneel",
    "mat work",
    "mat contact",
    "floor work",
    "headgear",
    "clothing friction",
    "equipment friction",
)

_HAND_SURFACE_REGIONS = frozenset({"hand", "fingers", "wrist", "forearm", "elbow"})
_FOOT_SURFACE_REGIONS = frozenset({"foot", "toe", "heel", "ankle", "achilles"})
_LEG_SURFACE_REGIONS = frozenset(
    {"knee", "shin", "calf", "quad", "quads", "hamstring", "groin", "hip", "glute", "glutes"}
)
_HEAD_SURFACE_REGIONS = frozenset({"head", "face", "eye", "jaw", "neck"})
_TORSO_SURFACE_REGIONS = frozenset(
    {
        "shoulder",
        "chest",
        "core",
        "obliques",
        "upper_back",
        "upper back",
        "lower_back",
        "lower back",
        "biceps",
        "triceps",
    }
)
_ALL_SURFACE_REGIONS = frozenset(
    {
        *_HAND_SURFACE_REGIONS,
        *_FOOT_SURFACE_REGIONS,
        *_LEG_SURFACE_REGIONS,
        *_HEAD_SURFACE_REGIONS,
        *_TORSO_SURFACE_REGIONS,
    }
)

_BAG_ACTIVITY_TERMS = ("bag work", "bagwork", "heavy bag", "hard bag", "bag round")
_PAD_ACTIVITY_TERMS = ("pad", "mitt")
_GRIP_ACTIVITY_TERMS = ("grip", "loaded carry", "farmer carry")
_LANDING_ACTIVITY_TERMS = ("landing", "plyo", "plyometric", "depth jump", "box jump", "hop")
_RUNNING_ACTIVITY_TERMS = ("run", "sprint", "roadwork", "skip", "rope", "footwork")
_KICKING_ACTIVITY_TERMS = ("kick", "kicking", "kickboxing", "muay thai")
_KNEELING_ACTIVITY_TERMS = ("kneel", "knee walk")
_GRAPPLING_ACTIVITY_TERMS = (
    "grappl",
    "wrestl",
    "clinch",
    "takedown",
    "sprawl",
    "mat work",
    "mat contact",
    "floor work",
)
_SPARRING_ACTIVITY_TERMS = ("spar", "live round", "live work", "competition")
_HEAD_ACTIVITY_TERMS = ("head contact", "head impact", "headgear")
_TORSO_FRICTION_TERMS = ("clothing friction", "equipment friction", "chest protector")


def _mapping_exposure_tags(mapping: Mapping[str, Any]) -> set[str]:
    """Normalized structured training tags on one session/block/exercise entry."""
    tags: set[str] = set()
    for key in _CONTACT_TAG_FIELDS:
        value = mapping.get(key)
        if isinstance(value, str):
            tags.add(_normalize_exposure_token(value))
        elif isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
            tags.update(_normalize_exposure_token(item) for item in value if item)
    return {tag for tag in tags if tag}


def _normalize_exposure_token(value: Any) -> str:
    return _clean(value).lower().replace("-", "_").replace(" ", "_")


def _text_mentions_exposure(text: str, terms: Sequence[str]) -> bool:
    """True when the prose names an exposure term that is not explicitly negated.

    ``no contact``, ``non-contact`` and ``contact-free`` all contain ``contact``;
    a plain substring search reads every one of them as contact work and puts a
    restriction on a session built to avoid exactly that.
    """
    for term in terms:
        start = 0
        while True:
            index = text.find(term, start)
            if index < 0:
                break
            before = text[:index]
            after = text[index + len(term) :]
            negated = any(before.endswith(prefix) for prefix in _CONTACT_NEGATION_PREFIXES) or any(
                after.startswith(suffix) for suffix in _CONTACT_NEGATION_SUFFIXES
            )
            if not negated:
                return True
            start = index + len(term)
    return False


def _structured_exposure_value(
    value: Any, *, negative_values: frozenset[str] = _NEGATIVE_EXPOSURE_VALUES
) -> bool | None:
    """Tri-state value for one authoritative structured exposure field."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if isinstance(value, bool):
        return value
    normalized = _normalize_exposure_token(value)
    if normalized in negative_values:
        return False
    return bool(normalized)


def _mapping_structured_exposure(
    mapping: Mapping[str, Any], axis: SurfaceExposureCode
) -> bool | None:
    """Authoritative structured declaration for one exposure axis.

    An explicit negative wins on its own axis, including normalized values such
    as ``non_contact`` and ``contact_free``. Athlete-facing prose is consulted
    only when this returns ``None``.
    """
    session_type = _normalize_exposure_token(mapping.get("session_type"))
    block_type = _normalize_exposure_token(mapping.get("block_type") or mapping.get("type"))
    tags = _mapping_exposure_tags(mapping)

    if axis == "contact_exposure":
        negative_values = _NEGATIVE_EXPOSURE_VALUES | _CONTACT_FREE_VALUES
        values = [session_type, block_type, *tags]
        fields = ("contact", "coach_led_contact", "contact_level", "sparring")
        positive_types = _CONTACT_SESSION_TYPES | _CONTACT_BLOCK_TYPES | _CONTACT_EXPOSURE_TAGS
    elif axis == "direct_impact_exposure":
        negative_values = _NEGATIVE_EXPOSURE_VALUES | _NO_IMPACT_VALUES
        values = [session_type, block_type, *tags]
        fields = (
            "impact",
            "direct_impact",
            "landing_impact",
            "impact_level",
            "impact_cost",
            "landing_cost",
        )
        positive_types = (
            _DIRECT_IMPACT_SESSION_TYPES
            | _DIRECT_IMPACT_BLOCK_TYPES
            | _DIRECT_IMPACT_EXPOSURE_TAGS
        )
    else:
        negative_values = _NEGATIVE_EXPOSURE_VALUES | _NO_FRICTION_VALUES
        values = [*tags]
        fields = ("friction", "repeated_friction", "friction_level")
        positive_types = _FRICTION_EXPOSURE_TAGS

    # An unrecognized contact level supplies no evidence of contact. Other
    # declarations and executable wording can still identify partner work.
    field_states = [
        _structured_exposure_value(mapping.get(field), negative_values=negative_values)
        for field in fields
        if field != "contact_level"
        or (isinstance(mapping.get(field), str)
            and _normalize_exposure_token(mapping[field]) in (negative_values | _CONTACT_LEVEL_VALUES))
    ]
    if any(value in negative_values for value in values) or False in field_states:
        return False
    if any(value in positive_types for value in values) or True in field_states:
        return True
    return None


def _mapping_executable_text(mapping: Mapping[str, Any]) -> str:
    if _is_non_physical_mapping(mapping):
        return ""
    fields = (*_ENTRY_NAME_FIELDS, "display_name", "block_type", "type", "focus")
    return " ".join(_clean(mapping.get(field)) for field in fields if mapping.get(field)).lower()


def _mapping_target_label(mapping: Mapping[str, Any], fallback: str) -> str:
    for field_name in ("display_name", *_ENTRY_NAME_FIELDS):
        label = _clean(mapping.get(field_name))
        if label:
            return label
    return fallback


def _declared_mapping_regions(mapping: Mapping[str, Any]) -> set[str]:
    declared = mapping.get("mechanical_load_regions")
    if isinstance(declared, str):
        values: Sequence[Any] = (declared,)
    elif isinstance(declared, Sequence) and not isinstance(declared, (str, bytes)):
        values = declared
    else:
        values = ()
    regions: set[str] = set()
    for value in values:
        normalized = _normalize_exposure_token(value)
        regions |= _resolve_injury_regions(_clean(value))
        if normalized in _ALL_SURFACE_REGIONS:
            regions.add(normalized)
    return regions


def _mapping_exposure_regions(
    mapping: Mapping[str, Any], axis: SurfaceExposureCode, text: str
) -> set[str]:
    """Canonical body regions exposed by this executable entry and axis."""
    regions = _declared_mapping_regions(mapping)
    tags = _mapping_exposure_tags(mapping)
    if tags & {"high_impact_lower", "high_impact_plyo", "landing_stress_high"}:
        regions |= _FOOT_SURFACE_REGIONS | _LEG_SURFACE_REGIONS

    if any(term in text for term in (*_BAG_ACTIVITY_TERMS, *_PAD_ACTIVITY_TERMS, *_GRIP_ACTIVITY_TERMS)):
        regions |= _HAND_SURFACE_REGIONS
    if any(term in text for term in (*_LANDING_ACTIVITY_TERMS, *_RUNNING_ACTIVITY_TERMS)):
        regions |= _FOOT_SURFACE_REGIONS | _LEG_SURFACE_REGIONS
    if any(term in text for term in _KICKING_ACTIVITY_TERMS):
        regions |= _FOOT_SURFACE_REGIONS | _LEG_SURFACE_REGIONS
    if any(term in text for term in _KNEELING_ACTIVITY_TERMS):
        regions |= _LEG_SURFACE_REGIONS
    if any(term in text for term in _HEAD_ACTIVITY_TERMS):
        regions |= _HEAD_SURFACE_REGIONS
    if any(term in text for term in _TORSO_FRICTION_TERMS):
        regions |= _TORSO_SURFACE_REGIONS

    # Live interpersonal work can expose any external body region. This is also
    # the only axis that conservatively matches an injury whose location is not
    # known; generic impact/friction never inherits that broad fallback.
    if axis == "contact_exposure" and (
        any(term in text for term in (*_SPARRING_ACTIVITY_TERMS, *_GRAPPLING_ACTIVITY_TERMS))
        or _mapping_structured_exposure(mapping, axis) is True
    ):
        regions |= _ALL_SURFACE_REGIONS
    elif axis == "friction_exposure" and any(
        term in text for term in _GRAPPLING_ACTIVITY_TERMS
    ):
        regions |= _ALL_SURFACE_REGIONS
    return regions


@lru_cache(maxsize=512)
def _scored_injury_location(text: str) -> str:
    from fightcamp.injury_scoring import score_injury_phrase

    return _normalize_exposure_token(score_injury_phrase(text).get("location")) if text else ""


def _surface_injury_regions(injury: Mapping[str, Any]) -> set[str]:
    """Canonical wound regions, using the shared injury location pipeline."""
    body_area = _clean(injury.get("body_area"))
    text = " ".join(
        part
        for part in (body_area, _clean(injury.get("label")), _clean(injury.get("description")))
        if part
    )
    regions = _resolve_injury_regions(body_area)
    regions |= _injury_text_regions(text)
    scored = _scored_injury_location(text)
    regions |= _resolve_injury_regions(scored)
    if scored in _ALL_SURFACE_REGIONS:
        regions.add(scored)
    return regions & _ALL_SURFACE_REGIONS


def _mapping_has_nested_entries(mapping: Mapping[str, Any]) -> bool:
    return any(
        isinstance(mapping.get(key), Sequence)
        and not isinstance(mapping.get(key), (str, bytes))
        and any(isinstance(item, Mapping) for item in mapping.get(key, ()))
        for key in ("blocks", "exercises", "movements", "items")
    )


def _session_surface_exposure(
    session: Mapping[str, Any] | None, injury: Mapping[str, Any]
) -> SurfaceSessionExposure:
    """Return only the session entries that expose this injury's body region."""
    if not isinstance(session, Mapping) or not session:
        return SurfaceSessionExposure()

    injury_regions = _surface_injury_regions(injury)
    targets: dict[SurfaceExposureCode, list[str]] = {
        "contact_exposure": [],
        "direct_impact_exposure": [],
        "friction_exposure": [],
    }
    mappings = _iter_session_mappings(session)
    has_nested_entries = _mapping_has_nested_entries(session)
    session_states = {
        axis: _mapping_structured_exposure(session, axis)
        for axis in targets
    }
    for index, mapping in enumerate(mappings):
        if mapping is session and has_nested_entries:
            continue
        text = _mapping_executable_text(mapping)
        fallback = "session" if mapping is session else f"block {index}"
        label = _mapping_target_label(mapping, fallback)
        for axis, terms in (
            ("contact_exposure", _CONTACT_EXPOSURE_TERMS),
            ("direct_impact_exposure", _DIRECT_IMPACT_EXPOSURE_TERMS),
            ("friction_exposure", _FRICTION_EXPOSURE_TERMS),
        ):
            structured = _mapping_structured_exposure(mapping, axis)
            if mapping is not session and session_states[axis] is False:
                structured = False
            exposed = structured is True or (
                structured is None and _text_mentions_exposure(text, terms)
            )
            if not exposed:
                continue
            exposed_regions = _mapping_exposure_regions(mapping, axis, text)
            relevant = bool(injury_regions & exposed_regions)
            if axis == "contact_exposure" and not injury_regions:
                relevant = True
            if relevant and label not in targets[axis]:
                targets[axis].append(label)

    # A positive parent declaration describes real session exposure even when
    # generic children cannot name the responsible block. Prefer child targets
    # when they exist; otherwise keep one session-level target, but only when the
    # parent's declared/inferred regions reach this injury. Generic direct impact
    # therefore never broadens to an unrelated wound.
    if has_nested_entries:
        session_text = _mapping_executable_text(session)
        session_label = _mapping_target_label(session, "session")
        for axis, state in session_states.items():
            if state is not True or targets[axis]:
                continue
            exposed_regions = _mapping_exposure_regions(session, axis, session_text)
            relevant = bool(injury_regions & exposed_regions)
            if axis == "contact_exposure" and not injury_regions:
                relevant = True
            if relevant:
                targets[axis].append(session_label)

    return SurfaceSessionExposure(
        contact_exposure=bool(targets["contact_exposure"]),
        direct_impact_exposure=bool(targets["direct_impact_exposure"]),
        friction_exposure=bool(targets["friction_exposure"]),
        contact_targets=tuple(targets["contact_exposure"]),
        direct_impact_targets=tuple(targets["direct_impact_exposure"]),
        friction_targets=tuple(targets["friction_exposure"]),
    )


def _session_has_contact(session: Mapping[str, Any] | None) -> bool:
    """True when today's session exposes live, full-contact partner work.

    Sparring, clinch, grappling, takedowns, live rounds and competition are
    contact; bag work and pad work are impact WITHOUT a partner and are not.
    Reuses the same structured-first, prose-fallback detection (with the "no
    contact" / "non-contact" negation guard) as the surface-injury evaluator, so
    the two never disagree about what counts as contact.
    """
    if not isinstance(session, Mapping) or not session:
        return False
    # An explicit contact-free declaration on the session as a whole wins outright.
    if _mapping_structured_exposure(session, "contact_exposure") is False:
        return False
    has_nested = _mapping_has_nested_entries(session)
    for mapping in _iter_session_mappings(session):
        if mapping is session and has_nested:
            continue
        structured = _mapping_structured_exposure(mapping, "contact_exposure")
        if structured is True:
            return True
        if structured is None and _text_mentions_exposure(
            _mapping_executable_text(mapping), _CONTACT_EXPOSURE_TERMS
        ):
            return True
    # A positive parent declaration whose children are too generic to name the
    # block still describes real contact exposure.
    if has_nested and _mapping_structured_exposure(session, "contact_exposure") is True:
        return True
    return False


# Reduced-intensity contact — technical-only, light, controlled, reduced-dose
# sparring — still classifies "high" on the risk axis (it is sparring), but it is
# NOT the hard, live contact the poor-sleep pull-back exists for. The schedule
# stamps a structured ``effective_load`` on coach-owned contact days
# (fightcamp: "hard" / "technical" / "reduced"), which is authoritative; session
# wording is the fallback for a day that carries only a label. Hard wording wins
# over a reduced marker, so a "hard sparring / controlled hard contact" day still
# reads as hard.
_HARD_CONTACT_LOAD = "hard"
_REDUCED_CONTACT_LOADS = frozenset({"technical", "reduced", "light"})
_HARD_CONTACT_TERMS = ("hard", "live", "full contact", "full-contact", "all-out", "all out", "competition")
_REDUCED_CONTACT_TERMS = ("technical", "light", "controlled", "reduced", "positional", "flow")


def _is_hard_live_contact(session: Mapping[str, Any] | None, session_risk: SessionRisk) -> bool:
    """True only for genuinely hard, live contact — not technical/light/controlled
    sparring.

    The risk classifier marks any sparring "high", so reduced-intensity contact
    (technical-only, light, controlled, reduced dose) would otherwise read as
    hard. The structured ``effective_load`` is authoritative; title/label wording
    is the fallback, and an unqualified live-contact session defaults to hard.
    """
    if session_risk != "high" or not _session_has_contact(session):
        return False
    load = _clean(session.get("effective_load")).lower() if isinstance(session, Mapping) else ""
    if load == _HARD_CONTACT_LOAD:
        return True
    if load in _REDUCED_CONTACT_LOADS:
        return False
    text = f"{_session_text(session)} {_mapping_executable_text(session)}".lower()
    if any(term in text for term in _HARD_CONTACT_TERMS):
        return True
    if any(term in text for term in _REDUCED_CONTACT_TERMS):
        return False
    return True


def _active_context_injury_stop(context: ReadinessContext) -> tuple[str, str] | None:
    """Return the active injury reason that should stop training.

    A worsening SURFACE injury is deliberately not a stop: it routes through the
    surface evaluator instead, which restricts contact rather than the session.
    The same holds for a wound whose own answers put it in medical review — the
    surface review pathway owns it and pulls back with wound-specific guidance,
    so treating it as a generic severe injury here would replace "Get this
    checked" with "Rehab only today" and drop the wound care entirely. Every
    other severe injury keeps the existing hard stop.
    """
    for injury in _active_open_injuries(context):
        label = _injury_label_of(injury)
        flag_id = _clean(injury.get("id"))
        if _clean(injury.get("severity")).lower() == "severe":
            if surface_wound_medical_review(injury) is not None:
                continue
            from fightcamp.injury_awareness import injury_stop_phrase

            return f"{injury_stop_phrase(dict(injury), label)}.", flag_id
        if _clean(injury.get("latest_reported_status")).lower() == "worse":
            if _surface_assessment(injury).is_surface:
                continue
            return f"The {_natural_injury_label(label)} injury is worse.", flag_id
    return None


# Injury consequence tier + severity + session exposure -> restriction floor.
# Severe/worse injuries are already stopped by _active_context_injury_stop, so this
# grades ONLY the moderate/mild high-consequence gap that severity+worse alone
# missed. Minor injuries (tier None: surface / soft-tissue / symptom) never reach
# here, so a bruise or blister keeps training by default.
_INJURY_FLOOR_RANK: dict[str | None, int] = {None: 0, "modify": 1, "pull_back": 2}


def _injury_floor_for(tier: str, severity: str, session_risk: SessionRisk) -> str | None:
    high = session_risk == "high"
    low = session_risk == "low"
    if tier == "neuro":
        # Head / neck / nerve tissue is not safe to train through on any session.
        return "pull_back"
    if tier == "structural":
        if severity == "mild":
            return None if low else "modify"
        return "modify" if low else "pull_back"
    if tier == "load_sensitive":
        if severity == "mild":
            return "modify" if high else None
        if high:
            return "pull_back"
        if low:
            return None
        return "modify"
    return None


def _context_injury_floor(
    context: ReadinessContext, session_risk: SessionRisk
) -> tuple[str | None, str, str, str]:
    """Strongest injury-driven restriction floor across active open injuries.

    Returns ``(floor, label, tier, injury_id)`` where ``floor`` is ``None`` /
    ``"modify"`` / ``"pull_back"``. Only open/monitoring injuries carrying a
    high-consequence tier participate; severe / worse are handled by
    ``_active_context_injury_stop``.
    """
    from .clinician_clearance import clinician_clears_baseline

    best_floor: str | None = None
    best_label = ""
    best_tier = ""
    best_injury_id = ""
    for injury in _active_open_injuries(context):
        tier = _clean(injury.get("consequence")).lower()
        if tier not in {"neuro", "structural", "load_sensitive"}:
            continue
        if tier == "load_sensitive" and clinician_clears_baseline(injury, contact=_session_has_contact(context.today_session)):
            continue
        # A skin wound never restricts load by the tissue UNDER it: a graze over
        # the ribs is a dressing problem, not a rib injury. Only a wound that
        # needs medical review (or is severe, stopped earlier) keeps a floor.
        assessment = _surface_assessment(injury)
        if assessment.is_surface and not assessment.needs_medical_review:
            continue
        severity = _clean(injury.get("severity")).lower() or "moderate"
        floor = _injury_floor_for(tier, severity, session_risk)
        if _INJURY_FLOOR_RANK[floor] > _INJURY_FLOOR_RANK[best_floor]:
            best_floor = floor
            best_tier = tier
            label = _clean(injury.get("label"))
            if not label:
                from api.contracts.injury_checkin import build_injury_label

                label = build_injury_label(injury.get("body_area"), injury.get("description"))
            best_label = label
            best_injury_id = _clean(injury.get("id"))
    return best_floor, best_label, best_tier, best_injury_id


def _injury_floor_pull_back(
    tier: str,
    label: str,
    injury_id: str,
    *,
    session_risk: SessionRisk,
    phase: str,
    contact_sport: bool,
) -> ReadinessAdjustment:
    """A type-aware pull-back for a moderate high-consequence injury. Head/neck use
    STOP-tone ``Rehab only today.`` copy; structural / tendon / joint use PULL BACK
    copy (recovery / light technical), scaled to the injury, not a blanket stop."""
    label = label or "injury"
    if tier == "neuro":
        title = "Rehab only today."
        reason = f"Your {label} involves head, neck, or nerve symptoms, so training is not safe today."
        action = "No sparring, impact or hard work today. Rest and monitor symptoms."
        safety = "Seek medical advice for worsening headache, dizziness, numbness, vision changes, or neck pain."
    elif tier == "structural":
        title = "Pull back today."
        reason = f"Your {label} needs load and impact kept off it today."
        action = "Skip sparring, clinch, rotation, heavy loading, and conditioning; keep it to light rehab or mobility."
        safety = "Seek medical advice if pain is sharp, worsening, unstable, or swelling increases."
    else:  # load_sensitive
        title = "Pull back today."
        reason = f"Hard work would overload your {label} today."
        action = "Skip sparring, hard bag work, plyos, and heavy loading; use rehab or light technical only."
        safety = "Seek medical advice if pain is sharp, unstable, swollen, or neurological."
    return ReadinessAdjustment(
        decision="pull_back",
        title=title,
        reason=reason,
        action=action,
        safety=safety,
        triggers=_with_context_triggers(
            "active_injury_restriction",
            f"active_injury_restriction:{injury_id}" if injury_id else "",
            session_risk=session_risk,
            phase=phase,
            contact_sport=contact_sport,
        ),
        session_risk=session_risk,
    )


def _surface_medical_review_adjustment(
    label: str,
    reason_code: str,
    injury_id: str,
    *,
    session_risk: SessionRisk,
    phase: str,
    contact_sport: bool,
) -> ReadinessAdjustment:
    """Safety/review pathway for a wound with infection, bleeding or drainage.

    Contact is blocked and the athlete is sent for review. Escalation beyond this
    stays with the existing medical-risk rules (severe injuries, red-flag symptoms
    and the admin/clinical review gates), which this deliberately does not
    duplicate.
    """
    natural_label = _natural_injury_label(label or "wound")
    if reason_code == "uncontrolled_bleeding":
        reason = f"Your {natural_label} is bleeding and not under control."
        safety = "Get bleeding controlled and seek medical advice before training."
    elif reason_code == "infection_signs":
        reason = f"Your {natural_label} is showing infection signs."
        safety = "Seek medical advice for spreading redness, pus, swelling, or fever."
    else:
        reason = f"Your {natural_label} needs checking before you train through it."
        safety = "Seek medical advice for spreading redness, pus, drainage, or fever."
    return ReadinessAdjustment(
        decision="pull_back",
        title="Get this checked.",
        reason=reason,
        action="No sparring, clinch, grappling, or bag work today; keep it clean and covered.",
        safety=safety,
        triggers=_with_context_triggers(
            "surface_injury_medical_review",
            f"surface_injury_medical_review:{injury_id}" if injury_id else "",
            _safety_check_code("surface_injury", "medical_review"),
            session_risk=session_risk,
            phase=phase,
            contact_sport=contact_sport,
        ),
        session_risk=session_risk,
    )


def _risk_adjustment(
    checkin: ReadinessCheckin,
    context: ReadinessContext,
    session_risk: SessionRisk,
    phase: str,
    *,
    support_session: bool = False,
) -> ReadinessAdjustment | None:
    flags = _active_safety_flags(checkin)
    contact_sport = _is_combat_contact_sport(context)

    # A wound showing infection signs, uncontrolled bleeding or drainage is a
    # medical question, not a dosage one, so it is assessed alongside the red
    # flags rather than down in the dosage rules. Severe wounds are excluded —
    # they keep the existing severe-injury gates.
    #
    # It is NOT, however, the strongest question. A red flag symptom, or an
    # unrelated severe / worsening non-surface injury, owns the decision; the
    # skin review is recorded as a safety check ON that stronger decision instead
    # of replacing it. Returning the review first meant an infected blister could
    # mask an active severe shoulder injury and downgrade "stop training" to
    # "get this checked".
    surface_review = _surface_medical_review(context)
    surface_review_check = (
        _safety_check_code("surface_injury", "medical_review") if surface_review is not None else ""
    )

    reported_symptoms = active_medical_hold_reasons(context.open_injuries)
    if reported_symptoms:
        return ReadinessAdjustment(
            decision="pull_back", title="No training today.",
            reason=f"Your current injury report includes {', '.join(reported_symptoms)}. Training is not safe today.",
            action="Stop training and seek medical advice.",
            triggers=_with_context_triggers("red_flag", "reported_medical_symptoms", *flags,
                surface_review_check, session_risk=session_risk, phase=phase, contact_sport=contact_sport),
            session_risk=session_risk,
        )

    if flags:
        trigger_text = ", ".join(_SAFETY_FLAG_LABELS[flag] for flag in flags)
        reason = (
            "You selected a red flag symptom, so training is not safe."
            if len(flags) == 1
            else f"You selected red flag symptoms ({trigger_text}), so training is not safe."
        )
        return ReadinessAdjustment(
            decision="pull_back",
            title="No training today.",
            reason=reason,
            action="Stop training and seek medical advice.",
            triggers=_with_context_triggers(*flags, "red_flag", surface_review_check, session_risk=session_risk, phase=phase, contact_sport=contact_sport),
            session_risk=session_risk,
        )

    active_injury_stop = _active_context_injury_stop(context)
    active_injury_stop_reason = active_injury_stop[0] if active_injury_stop else None
    active_injury_stop_id = active_injury_stop[1] if active_injury_stop else ""
    # A blanket "my injury is worse" answer must not stop all training when the
    # only thing being tracked is skin: that routes through the surface evaluator
    # (contact restriction), never a rehab-only day.
    declared_worse = checkin.active_injury == "worse" and not _all_active_injuries_are_routable_surface(
        context
    )
    # The stop below is exempted for a support session, so the skin review keeps
    # its own pathway there — a safe-filler day does not make an infected wound
    # safe to leave unassessed.
    stronger_injury_stop = (declared_worse or active_injury_stop_reason is not None) and not support_session

    if surface_review is not None and not stronger_injury_stop:
        review_label, review_reason, review_injury_id = surface_review
        return _surface_medical_review_adjustment(
            review_label,
            review_reason,
            review_injury_id,
            session_risk=session_risk,
            phase=phase,
            contact_sport=contact_sport,
        )

    # A low-cost support / filler session (mental cue work, breathing/sleep reset,
    # mobility or rehab touch) carries no meaningful physical stress, so an injury
    # or high pain must NOT hard-block it — it is exactly the safe work an injury
    # STOP recommends. Acute red-flag symptoms above still stop everything.
    if support_session:
        return None

    if declared_worse or active_injury_stop_reason is not None:
        context_reason = active_injury_stop_reason or "The injury is worse."
        reason = f"{context_reason} Hard combat work is not safe today."
        action = "No sparring, live rounds, clinch work, hard bag work, or conditioning."
        if session_risk == "low":
            reason = f"{context_reason} Hard training is not safe today."
            action = "Use mobility, rehab, or light shadowboxing only."
        return ReadinessAdjustment(
            decision="pull_back",
            title="Rehab only today.",
            reason=reason,
            action=action,
            safety="Seek medical advice if pain is sharp, unstable, swollen, or neurological.",
            triggers=_with_context_triggers(
                "active_injury_worse",
                (
                    f"active_injury_worse:{active_injury_stop_id}"
                    if active_injury_stop_id
                    else ""
                ),
                # The skin wound was still assessed; it just did not win. Recording
                # it here is what keeps "checked" distinct from "not looked at".
                surface_review_check,
                session_risk=session_risk,
                phase=phase,
                contact_sport=contact_sport,
            ),
            session_risk=session_risk,
        )

    head_impact = _recent_head_impact_when(context)
    if head_impact:
        return ReadinessAdjustment(
            decision="pull_back",
            title="No contact today.",
            reason=f"You reported being rocked or dropped {head_impact}.",
            action="No sparring, pads or contact. Keep to light, non-contact work only if you feel completely normal.",
            safety=HEAD_IMPACT_SAFETY,
            triggers=_with_context_triggers(
                "recent_head_impact",
                session_risk=session_risk,
                phase=phase,
                contact_sport=contact_sport,
            ),
            session_risk=session_risk,
        )

    if checkin.pain == "high":
        return ReadinessAdjustment(
            decision="pull_back",
            title="Rehab only today.",
            reason="Pain is high, so contact and impact are not safe today.",
            action="Use rehab or easy mobility only; skip sparring, pads, bag work, and conditioning.",
            triggers=_with_context_triggers(
                "pain_high",
                session_risk=session_risk,
                phase=phase,
                contact_sport=contact_sport,
            ),
            session_risk=session_risk,
        )

    return None


# A rocked/dropped report rules out contact for the day it happened and the next.
# It is a floor, never a clearance: whether contact may resume is for a medical
# professional and the admin review the report opened, not this check-in.
HEAD_IMPACT_WINDOW_DAYS = 1
HEAD_IMPACT_SAFETY = (
    "If you get a headache, dizziness, nausea, confusion, memory problems or blurred "
    "vision, stop and get checked by a medical professional. Tell your coach."
)


def _recent_head_impact_when(context: ReadinessContext) -> str:
    """'today' or 'yesterday' for a rocked report inside the window, else ''."""
    try:
        reported = date.fromisoformat(str(context.last_head_impact_day or "")[:10])
        today = date.fromisoformat(str(context.training_day or "")[:10])
    except ValueError:
        return ""
    days_ago = (today - reported).days
    if days_ago < 0 or days_ago > HEAD_IMPACT_WINDOW_DAYS:
        return ""
    return "today" if days_ago == 0 else "yesterday"


def _append_unique(values: list[str], value: str) -> None:
    if value and value not in values:
        values.append(value)


def _collect_soft_warnings(
    *,
    checkin: ReadinessCheckin,
    context: ReadinessContext,
    session_risk: SessionRisk,
    phase: str,
    repeated_poor: bool,
    fight_week: bool,
) -> _SoftWarningState:
    triggers: list[str] = []
    current_effective: list[str] = []
    trend_effective: list[str] = []
    context_effective: list[str] = []
    prior_rows = _prior_unique_checkins(context)
    poor = checkin.sleep == "poor"
    flat = checkin.body == "flat"
    manageable_pain = checkin.pain == "manageable"
    recent_hard_count = _recent_hard_session_count(context)
    recent_hard = checkin.previous_session == "very_hard" or recent_hard_count >= 2
    # Only a genuinely load-relevant injury (neurological / structural /
    # load-sensitive / any other non-surface injury) counts against a hard
    # session. A stable blister or graze is skin, and must not quietly reduce
    # sparring through the generic tracked-injury warning.
    tracked_injury = _has_load_relevant_injury(checkin, context)
    poor_sleep_streak = _three_day_streak(
        checkin.sleep,
        prior_rows,
        "sleep",
        {"poor"},
        training_day=context.training_day,
    )
    flat_body_streak = _three_day_streak(
        checkin.body,
        prior_rows,
        "body",
        {"flat"},
        training_day=context.training_day,
    )
    pain_streak = _three_day_streak(
        checkin.pain,
        prior_rows,
        "pain",
        {"manageable", "high"},
        training_day=context.training_day,
    )
    pain_worsening = _pain_worsening_trend(checkin, prior_rows)

    if poor:
        _append_unique(triggers, "poor_sleep")
        if poor_sleep_streak:
            _append_unique(triggers, "poor_sleep_3_day_streak")
            _append_unique(trend_effective, "poor_sleep_3_day_streak")
        else:
            _append_unique(current_effective, "poor_sleep")
    if flat:
        _append_unique(triggers, "flat_body")
        if flat_body_streak:
            _append_unique(triggers, "flat_body_3_day_streak")
            _append_unique(trend_effective, "flat_body_3_day_streak")
        else:
            _append_unique(current_effective, "flat_body")
    if manageable_pain:
        _append_unique(triggers, "manageable_pain")
        if pain_streak:
            _append_unique(triggers, "pain_3_day_streak")
            _append_unique(trend_effective, "pain_3_day_streak")
        if pain_worsening:
            _append_unique(triggers, "pain_worsening_trend")
            _append_unique(trend_effective, "pain_worsening_trend")
        if not pain_streak and not pain_worsening:
            _append_unique(current_effective, "manageable_pain")
    if tracked_injury and session_risk == "high":
        _append_unique(triggers, "tracked_injury_high_risk_session")
        for injury_id in _load_relevant_injury_ids(context):
            _append_unique(triggers, f"tracked_injury_high_risk_session:{injury_id}")
        _append_unique(context_effective, "tracked_injury_high_risk_session")
    if recent_hard and phase in {"SPP", "TAPER", "REINTEGRATION"}:
        _append_unique(triggers, "recent_hard_session")
        _append_unique(context_effective, "recent_hard_session")
    if repeated_poor:
        _append_unique(triggers, "repeated_poor_readiness")
        if not trend_effective:
            _append_unique(context_effective, "repeated_poor_readiness")

    if recent_hard_count >= 2 and _current_is_poor_readiness(checkin):
        _append_unique(triggers, "recent_hard_load_plus_poor_today")
        if len(current_effective) == 1 and not trend_effective and not context_effective:
            current_effective.clear()
        _append_unique(context_effective, "recent_hard_load_plus_poor_today")

    # Camp context, recorded separately from here on. It is still only attached
    # when a real signal fired, because on a clean day the phase is just the
    # plan and there is nothing for it to qualify.
    modifiers: list[str] = []
    has_signal = bool(current_effective or trend_effective or context_effective)
    # Fight week leads: it is the more immediate fact, and the phase mostly
    # follows from it.
    if fight_week and has_signal:
        _append_unique(triggers, "fight_week")
        _append_unique(modifiers, "fight_week")

    if phase == "TAPER" and has_signal:
        _append_unique(triggers, "taper_poor_readiness")
        _append_unique(modifiers, "taper_poor_readiness")
    elif phase == "REINTEGRATION" and has_signal:
        _append_unique(triggers, "reintegration_poor_readiness")
        _append_unique(modifiers, "reintegration_poor_readiness")

    return _SoftWarningState(
        triggers=tuple(dict.fromkeys(triggers)),
        signals=tuple(dict.fromkeys([*trend_effective, *current_effective, *context_effective])),
        modifiers=tuple(dict.fromkeys(modifiers)),
    )


def _has_pain_warning(warnings: Sequence[str]) -> bool:
    return bool({"manageable_pain", "pain_3_day_streak", "pain_worsening_trend"} & set(warnings))


def _filter_warnings(warnings: Sequence[str]) -> list[str]:
    """Drop labels fully covered by a stronger co-occurring signal so the athlete
    never reads the same thing twice in one sentence. The message tier keys off the
    filtered count too, so a pair that collapses to one label never claims to be
    "multiple"."""
    display = list(warnings)
    if "recent_hard_load_plus_poor_today" in display and "recent_hard_session" in display:
        display.remove("recent_hard_session")
    if "pain_worsening_trend" in display and "pain_3_day_streak" in display:
        display.remove("pain_3_day_streak")
    return display


def _warning_source_labels(warnings: Sequence[str]) -> tuple[str, ...]:
    display = _filter_warnings(warnings)
    return tuple(_WARNING_SOURCE_LABELS.get(warning, warning.replace("_", " ")) for warning in display)


def _join_warning_labels(warnings: Sequence[str]) -> str:
    labels = _warning_source_labels(warnings)
    if len(labels) <= 2:
        return " and ".join(labels)
    return f"{', '.join(labels[:-1])}, and {labels[-1]}"


def _specific_soft_warning_message(
    warning: str,
    *,
    session_risk: SessionRisk,
) -> tuple[RecommendationDecision, str, str, str]:
    if warning == "poor_sleep_3_day_streak":
        return (
            "modify",
            "Session reduced.",
            "Poor sleep has built up for 3 days, so your body has less room to recover.",
            "Cut 1 round and remove conditioning today.",
        )

    if warning == "flat_body_3_day_streak":
        return (
            "modify",
            "Intensity capped.",
            "Your body has felt flat for 3 days, so speed and reactions may drop.",
            "Keep rounds technical and stay away from all-out work.",
        )

    if warning == "pain_3_day_streak":
        return (
            "modify",
            "Load reduced.",
            "Pain has shown up for 3 days, so the area needs protection.",
            "Skip sparring, clinch pressure, hard bag work, and conditioning.",
        )

    if warning == "pain_worsening_trend":
        return (
            "modify",
            "Load reduced.",
            "Pain is getting worse, so hard combat work needs to be limited.",
            "Skip sparring, clinch pressure, hard bag work, and conditioning.",
        )

    if warning == "recent_hard_load_plus_poor_today":
        return (
            "modify",
            "Session reduced.",
            "Your recent training load was high, and today's check-in is poor.",
            "Keep rounds controlled and remove tiring extras.",
        )

    if warning == "poor_sleep":
        reason = "Poor sleep means your body has less room to recover today."
        action = "Cut 1 round and do not add extra conditioning."
        if session_risk == "high":
            reason = "Poor sleep before hard combat work raises injury risk today."
            action = "Skip sparring, hard rounds, and conditioning finishers."
        elif session_risk == "low":
            reason = "Poor sleep means your body has less room to recover, but today's work is light."
            action = "Keep the easy work and cut anything extra."
        return "modify", "Session reduced.", reason, action

    if warning == "flat_body":
        reason = "A flat body lowers speed, reactions, and sharpness today."
        action = "Keep rounds technical and stay away from all-out work."
        if session_risk == "high":
            reason = "A flat body lowers reaction speed and defensive sharpness today."
            action = "No sparring, hard bag rounds, or max-output conditioning."
        return "modify", "Intensity capped.", reason, action

    if warning == "manageable_pain":
        reason = "Manageable pain means the area needs protection today."
        action = "Avoid painful shots, clinch positions, impact, and hard conditioning."
        if session_risk == "high":
            reason = "Manageable pain before contact work means the area needs extra protection today."
            action = "Skip sparring, clinch pressure, hard bag work, and conditioning."
        return "modify", "Load reduced.", reason, action

    if warning == "repeated_poor_readiness":
        return (
            "modify",
            "Session reduced.",
            "Your last few check-ins have been rough, so ease off today.",
            "Cut rounds and intensity today. Do not add conditioning.",
        )

    if warning == "tracked_injury_high_risk_session":
        return (
            "modify",
            "Load controlled.",
            "An active injury means hard combat work needs to be limited today.",
            "Remove sparring, clinch pressure, hard bag work, and all-out rounds.",
        )

    if warning == "recent_hard_session":
        return (
            "modify",
            "Session reduced.",
            "Your recent training load was high, so quality matters more today.",
            "Keep rounds controlled and remove tiring extras.",
        )

    if warning == "taper_poor_readiness":
        return (
            "modify",
            "Session reduced.",
            "You are in taper, so sharpness matters more than extra work today.",
            "Keep speed and timing work only; remove tiring rounds.",
        )

    if warning == "reintegration_poor_readiness":
        return (
            "modify",
            "Session reduced.",
            "You are rebuilding, so hard combat work needs to stay controlled today.",
            "Keep it light and remove tiring rounds.",
        )

    return "modify", "Session adjusted.", "Your body needs a safer dose today.", "Reduce volume and keep the work clean."


def _strength_soft_override(warning: str, session_risk: SessionRisk) -> tuple[str | None, str] | None:
    """Reframe one soft-warning modify for a strength-dominant session.

    Returns ``(reason_override, action)`` in sets / load / reps-in-reserve terms —
    the actual strength levers, not the combat "rounds" default. ``reason_override``
    is ``None`` when the default reason is already modality-neutral. Returns ``None``
    for a warning with no strength-specific framing, so the default copy stands.
    """
    if warning == "poor_sleep_3_day_streak":
        return None, "Cut total sets and keep loads submaximal (2-3 reps in reserve). Add no extra work."
    if warning == "flat_body_3_day_streak":
        return (
            "Your body has felt flat for 3 days, so force output and bar speed may drop.",
            "Cap intensity: moderate loads, fast crisp reps, no near-max sets.",
        )
    if warning == "pain_3_day_streak":
        return None, "Skip heavy loading and painful ranges; keep light, controlled rehab-style sets only."
    if warning == "pain_worsening_trend":
        return (
            "Pain is getting worse, so heavy loading needs to be limited.",
            "Skip heavy loading and painful ranges; keep light, controlled rehab-style sets only.",
        )
    if warning == "recent_hard_load_plus_poor_today":
        return None, "Keep loads controlled, cut back-off sets, and add nothing extra."
    if warning == "poor_sleep":
        action = "Drop 1 set per main lift, leave 2-3 reps in reserve, and skip optional accessories."
        reason: str | None = None
        if session_risk == "high":
            reason = "Poor sleep before heavy loading raises injury risk today."
            action = "No maxes or grinders today: cap the top sets and cut back-off volume."
        elif session_risk == "low":
            action = "Keep the light lifts and cut anything extra."
        return reason, action
    if warning == "flat_body":
        action = "Keep the lifts crisp: moderate loads, stop well short of failure, no maxes."
        if session_risk == "high":
            action = "No maxes or grinders today; keep bar speed fast and cut back-off volume."
        return "A flat body lowers force output and bar speed today.", action
    if warning == "manageable_pain":
        if session_risk == "high":
            return (
                "Manageable pain before heavy loading means the area needs extra protection today.",
                "Skip heavy loading and painful ranges; keep light, controlled rehab-style sets only.",
            )
        return None, "Cut sets on anything that loads the sore area, avoid painful ranges, and skip max loads."
    if warning == "repeated_poor_readiness":
        return None, "Cut sets and load today. Add no extra work."
    if warning == "tracked_injury_high_risk_session":
        return (
            "An active injury means heavy loading needs to be limited today.",
            "Keep heavy load off the injured area: cut sets and use lighter, controlled loads.",
        )
    if warning == "recent_hard_session":
        return None, "Keep loads controlled and cut back-off sets."
    if warning == "taper_poor_readiness":
        return None, "Keep the main lift crisp and light; drop the back-off volume."
    if warning == "reintegration_poor_readiness":
        return (
            "You are rebuilding, so heavy loading needs to stay controlled today.",
            "Keep loads light and volume low.",
        )
    return None


def _mixed_soft_override(warning: str, session_risk: SessionRisk) -> tuple[str | None, str] | None:
    """Reframe one soft-warning modify for a session that trains BOTH levers.

    A mixed day is lifting alongside combat/conditioning work, so the combat-only
    default ("Cut 1 round…") addresses just half of it and leaves the loading
    unmentioned. These name both levers — rounds/conditioning AND sets/load — so
    the advice covers the whole session. Same contract as
    ``_strength_soft_override``: ``(reason_override, action)``, or ``None`` to keep
    the default copy.
    """
    if warning == "poor_sleep_3_day_streak":
        return None, "Cut 1 round, drop a set per main lift, and remove conditioning today."
    if warning == "flat_body_3_day_streak":
        return (
            "Your body has felt flat for 3 days, so speed, reactions, and bar speed may drop.",
            "Keep rounds technical and loads moderate; no all-out work or near-max sets.",
        )
    if warning == "pain_3_day_streak":
        return None, "Skip sparring, hard bag work, conditioning, and heavy loading; avoid painful ranges."
    if warning == "pain_worsening_trend":
        return (
            "Pain is getting worse, so hard combat work and heavy loading need to be limited.",
            "Skip sparring, hard bag work, conditioning, and heavy loading; avoid painful ranges.",
        )
    if warning == "recent_hard_load_plus_poor_today":
        return None, "Keep rounds and loads controlled, cut back-off sets, and add nothing extra."
    if warning == "poor_sleep":
        action = "Cut 1 round, drop a set per main lift, and add no extra conditioning."
        reason: str | None = None
        if session_risk == "high":
            reason = "Poor sleep before hard combat work and heavy loading raises injury risk today."
            # Semicolon, not a trailing "and" clause: the contact-sport suffix is
            # appended to this string on high-risk contact days.
            action = "Skip sparring and hard rounds; cap the top sets."
        elif session_risk == "low":
            # Default low-risk copy ("Keep the easy work and cut anything extra") is
            # already lever-neutral.
            return None, ""
        return reason, action
    if warning == "flat_body":
        action = "Keep rounds technical and loads moderate; nothing all-out."
        if session_risk == "high":
            action = "No sparring or max-output conditioning; no near-max sets."
        return "A flat body lowers speed, reactions, and force output today.", action
    if warning == "manageable_pain":
        if session_risk == "high":
            return (
                "Manageable pain before contact work and heavy loading means the area needs extra protection today.",
                "Skip sparring, clinch pressure, hard bag work, conditioning, and heavy loading.",
            )
        return None, "Avoid painful shots, impact, hard conditioning, and loading the sore area."
    if warning == "repeated_poor_readiness":
        return None, "Cut rounds, sets, and intensity today. Add no extra work."
    if warning == "tracked_injury_high_risk_session":
        return (
            "An active injury means hard combat work and heavy loading need to be limited today.",
            "Remove sparring, clinch pressure, and all-out rounds, and keep heavy load off the injured area.",
        )
    if warning == "recent_hard_session":
        return None, "Keep rounds and loads controlled, and remove tiring extras."
    if warning == "taper_poor_readiness":
        return None, "Keep speed and timing work sharp and the lifts light; drop the tiring volume."
    if warning == "reintegration_poor_readiness":
        return (
            "You are rebuilding, so hard combat work and heavy loading need to stay controlled today.",
            "Keep rounds and loads light, and volume low.",
        )
    return None


# Per-modality single-warning reframes. Modalities absent here (combat,
# conditioning, unknown) keep the default copy unchanged.
_MODALITY_SOFT_OVERRIDES: dict[Modality, Callable[[str, SessionRisk], tuple[str | None, str] | None]] = {
    "strength": _strength_soft_override,
    "mixed": _mixed_soft_override,
}


def _for_modality(modality: Modality, *, strength: str, mixed: str, default: str) -> str:
    """Pick copy for the modality, falling back to the combat-framed default."""
    if modality == "strength":
        return strength
    if modality == "mixed":
        return mixed
    return default


def _modality_specific_soft_warning_message(
    warning: str,
    *,
    session_risk: SessionRisk,
    modality: Modality,
) -> tuple[RecommendationDecision, str, str, str]:
    """Single-warning message, reframed for strength / mixed sessions where it differs."""
    decision, title, reason, action = _specific_soft_warning_message(warning, session_risk=session_risk)
    override_for = _MODALITY_SOFT_OVERRIDES.get(modality)
    if override_for is not None:
        override = override_for(warning, session_risk)
        if override is not None:
            reason_override, action_override = override
            if action_override:
                action = action_override
            if reason_override:
                reason = reason_override
    return decision, title, reason, action


def _soft_warning_message(
    warnings: Sequence[str],
    *,
    session_risk: SessionRisk,
    phase: str,
    fight_week: bool,
    modality: Modality = "unknown",
) -> tuple[RecommendationDecision, str, str, str]:
    # Count off the filtered set so a pair that collapses to one display label
    # (e.g. worsening pain absorbing the pain streak) drops to the single-warning
    # message instead of claiming "multiple" and then listing one.
    warnings = _filter_warnings(warnings)
    warning_count = len(warnings)
    # The reason no longer lists what fired. The card's TRIGGER row enumerates the
    # signals and its CONTEXT row the camp context, so repeating them here read as
    # the same thing twice — and the old lead-in ("Multiple warning signs are
    # showing: poor sleep, the taper phase, and fight week") swept the phase into
    # the list as though being close to a fight were a symptom.
    # Only the SIGNALS decide here: how exposed the athlete is today, and whether
    # one of the signals is pain. Camp context deliberately has no say at this
    # point — it gets exactly one place to act, ``_escalate_for_stakes``, which
    # requires costly exposure. Letting the calendar promote here as well meant
    # the same three signals on the same medium-risk session were a reduced
    # session in GPP and a pull-back in taper, which is the behaviour this whole
    # split exists to remove.
    if warning_count >= 3:
        if session_risk == "high" or _has_pain_warning(warnings):
            return (
                "pull_back",
                "Pull back today.",
                _for_modality(
                    modality,
                    strength="Your readiness is too low for heavy loading today.",
                    mixed="Your readiness is too low for hard combat work or heavy loading today.",
                    default="Your readiness is too low for hard combat work today.",
                ),
                _for_modality(
                    modality,
                    strength="Skip heavy loading today. Use recovery or light mobility instead.",
                    mixed="Skip hard combat work and heavy loading today. Use recovery or light mobility instead.",
                    default="Skip hard combat work today. Use recovery or light mobility instead.",
                ),
            )
        return (
            "modify",
            "Session reduced.",
            _for_modality(
                modality,
                strength="Your readiness is down, so reduce heavy loading today.",
                mixed="Your readiness is down, so reduce hard combat work and heavy loading today.",
                default="Your readiness is down, so reduce hard combat work today.",
            ),
            _for_modality(
                modality,
                strength="Cut sets, cap load, and add no extra work.",
                mixed="Cut rounds and sets, cap intensity and load, and add no extra work.",
                default="Cut rounds, cap intensity, and remove conditioning.",
            ),
        )

    if warning_count == 2:
        return (
            "modify",
            "Session reduced.",
            _for_modality(
                modality,
                strength="Your readiness is down, so reduce heavy loading today.",
                mixed="Your readiness is down, so reduce hard combat work and heavy loading today.",
                default="Your readiness is down, so reduce hard combat work today.",
            ),
            _for_modality(
                modality,
                strength="Cut the heavy top sets and back-off volume, and keep the remaining lifts controlled.",
                mixed="Skip sparring and hard rounds, cut the heavy top sets, and keep the rest controlled.",
                default="Skip sparring, hard rounds, and conditioning finishers, "
                "and keep the remaining rounds controlled.",
            ),
        )

    if warning_count == 1:
        return _modality_specific_soft_warning_message(
            warnings[0], session_risk=session_risk, modality=modality
        )

    if fight_week:
        return (
            "train_as_planned",
            "Sharp work only.",
            "Fight week rewards freshness, not extra fatigue.",
            _for_modality(
                modality,
                strength="Keep the lifting light and sharp; leave the volume alone.",
                mixed="Keep timing and speed work sharp and the lifting light; leave the volume alone.",
                default="Keep timing, speed, and rhythm work; leave conditioning volume alone.",
            ),
        )

    if phase == "TAPER":
        return (
            "train_as_planned",
            "Sharp work only.",
            "You are in taper, so sharpness matters more than extra work today.",
            _for_modality(
                modality,
                strength="Keep the lifts fast and light; drop the tiring back-off sets.",
                mixed="Keep speed and timing work sharp and the lifts light; drop the tiring volume.",
                default="Keep speed and timing work only; remove tiring rounds.",
            ),
        )

    return (
        "train_as_planned",
        "Full session.",
        "Sleep, body and pain all check out.",
        _for_modality(
            modality,
            strength="Run the planned work and keep the lifts crisp.",
            mixed="Run the planned work and keep the rounds and lifts crisp.",
            default="Run the planned work and keep the rounds clean.",
        ),
    )


def _first_active_open_injury(context: ReadinessContext) -> Mapping[str, Any] | None:
    for injury in context.open_injuries:
        if _clean(injury.get("status")).lower() not in {"open", "monitoring"}:
            continue
        return injury
    return None


def _first_active_open_injury_label(context: ReadinessContext) -> str:
    injury = _first_active_open_injury(context)
    if injury is not None:
        label = _clean(injury.get("label"))
        if label:
            return label
        from api.contracts.injury_checkin import build_injury_label

        return build_injury_label(injury.get("body_area"), injury.get("description"))
    return ""


# Short green-light coaching cues for every canonical injury type. These do not
# decide whether training is allowed; the consequence/severity/session gates above
# remain authoritative. They only replace the generic hygiene sentence once the
# engine has already landed on ``train_as_planned``.
#
# Hygiene language is deliberately limited to taxonomy-backed surface injuries.
# An unknown label must never imply an open wound just because an injury exists.
_GREEN_INJURY_ACTIONS: dict[str, str] = {
    "sprain": "Keep the {label} stable and stop if it gives way.",
    "strain": "Ease into the session and stop if the {label} pulls or sharpens.",
    "tightness": "Ease into the session and stop if the {label} builds.",
    "contusion": "Protect the {label} from direct contact and stop if pain or swelling builds.",
    "swelling": "Keep load off the {label} and stop if the swelling increases.",
    "tendonitis": "Warm up gradually and stop if the {label} becomes more irritated.",
    "impingement": "Stay out of pinching ranges and stop if the {label} catches.",
    "instability": "Keep the {label} stable and controlled; stop if it gives way.",
    "stiffness": "Ease through a comfortable range and stop if the {label} locks or worsens.",
    "pain": "Stay in a comfortable range and stop if the {label} builds or sharpens.",
    "soreness": "Warm up gradually and stop if the {label} gets worse.",
    "hyperextension": "Avoid forced end range and stop if the {label} feels unstable or painful.",
    "abrasion": "Keep the {label} clean and covered; stop if it opens or bleeds.",
    "cut": "Keep the {label} clean and covered; stop if it reopens or bleeds.",
    "laceration": "Keep the {label} clean and covered; stop if it reopens or bleeds.",
    "graze": "Keep the {label} clean and covered; stop if it opens or bleeds.",
    "blister": "Keep the {label} clean and covered; stop if it opens or rubs.",
    "unspecified": "Protect the {label} and stop if it worsens.",
    "acl_tear": "Keep load and twisting off the {label}; stick to cleared rehab only.",
    "ligament_tear": "Keep load and twisting off the {label}; stick to cleared rehab only.",
    "mcl_tear": "Keep load and twisting off the {label}; stick to cleared rehab only.",
    "lcl_tear": "Keep load and twisting off the {label}; stick to cleared rehab only.",
    "pcl_tear": "Keep load and twisting off the {label}; stick to cleared rehab only.",
    "tendon_rupture": "Keep load off the {label}; stick to cleared rehab only.",
    "muscle_rupture": "Keep load off the {label}; stick to cleared rehab only.",
    "fracture": "Keep load and impact off the {label}; follow your clearance plan.",
    "dislocation": "Keep the {label} supported and within your cleared range.",
    "concussion": "No contact or hard work; follow your return-to-play clearance.",
    "post_surgery": "Stay within the cleared plan for the {label}; do not add extra work.",
    "infection": "Do not train through the {label}; get it medically reviewed.",
    "acute_nerve_issue": "Avoid loading the {label}; get worsening numbness or weakness reviewed.",
    "nerve_involvement": "Avoid loading the {label}; get worsening numbness or weakness reviewed.",
    "hernia": "Avoid heavy loading or straining; follow your clearance plan for the {label}.",
}


def _natural_injury_label(label: str) -> str:
    """Lower a sentence-internal display label while preserving ACL/MCL-style acronyms."""
    cleaned = _clean(label) or "injury"
    first_word = cleaned.split(maxsplit=1)[0]
    if len(first_word) > 1 and first_word.isupper():
        return cleaned
    return cleaned[:1].lower() + cleaned[1:]


def _resolved_injury_type(injury: Mapping[str, Any]) -> str:
    """Resolve a canonical taxonomy type from structured fields or stored text."""
    from fightcamp.injury_taxonomy import INJURY_TAXONOMY

    def canonical(value: Any) -> str:
        return _clean(value).lower().replace("-", "_").replace(" ", "_")

    # Prefer exact structured values when a caller already carries them. A guided
    # surface subtype is also authoritative when it is one of the canonical skin
    # types; the umbrella ``surface_injury`` alone is intentionally not enough.
    for field_name in ("triage_category", "injury_type", "rehab_type", "surface_type"):
        candidate = canonical(injury.get(field_name))
        if candidate in INJURY_TAXONOMY:
            return candidate

    text = " ".join(
        part
        for part in (
            _clean(injury.get("body_area")),
            _clean(injury.get("description")),
            _clean(injury.get("label")),
        )
        if part
    )
    return _scored_injury_type(text)


@lru_cache(maxsize=512)
def _scored_injury_type(text: str) -> str:
    """Canonical taxonomy type scored from an injury's stored text.

    Memoized on the text: the same flag is classified several times while one
    decision is built (surface routing, load relevance, green-light copy), and
    the scorer is pure, so scoring it once per distinct string is enough.
    """
    from fightcamp.injury_scoring import score_injury_phrase
    from fightcamp.injury_taxonomy import INJURY_TAXONOMY

    scored = score_injury_phrase(text) if text else {}
    # Structural diagnoses are deliberately emitted as triage_category while
    # ordinary rehab types are emitted as injury_type/rehab_type.
    for field_name in ("triage_category", "injury_type", "rehab_type"):
        candidate = _clean(scored.get(field_name)).lower().replace("-", "_").replace(" ", "_")
        if candidate in INJURY_TAXONOMY:
            return candidate
    return "unspecified"


def _green_injury_action(injury: Mapping[str, Any], label: str) -> str:
    injury_type = _resolved_injury_type(injury)
    template = _GREEN_INJURY_ACTIONS.get(injury_type, _GREEN_INJURY_ACTIONS["unspecified"])
    return template.format(label=_natural_injury_label(label))


def _injury_text_regions(text: str) -> set[str]:
    """Canonical injury regions named anywhere in a piece of injury text.

    Uses whole-phrase matching (``fightcamp.normalization.phrase_in_text``), not a
    bare substring check — a naive ``"disc" in text`` would misfire on "knee
    DISComfort" and wrongly add lower_back as an injured region.
    """
    cleaned = _clean(text).lower().replace("_", " ")
    if not cleaned:
        return set()
    try:
        from fightcamp.injury_exclusion_rules import INJURY_REGION_KEYWORDS
        from fightcamp.normalization import phrase_in_text
    except Exception:  # pragma: no cover - region map always importable in-app
        return set()
    regions: set[str] = set()
    for region, keywords in INJURY_REGION_KEYWORDS.items():
        if any(phrase_in_text(cleaned, keyword) for keyword in keywords):
            regions.add(region)
    return regions


def _resolve_injury_regions(value: str) -> set[str]:
    """Canonical regions for one injury value, structured resolution first.

    A structured location string (the check-in's ``body_area``/``active_injury``,
    e.g. "shoulder", "quad") is resolved through the same canonical
    location/synonym registry the injury-exclusion engine uses
    (``get_exclusion_regions``) before falling back to free-text keyword
    matching, so a specific structured value is never diluted by a broader
    substring scan.
    """
    cleaned = _clean(value)
    if not cleaned:
        return set()
    try:
        from fightcamp.injury_exclusion_rules import get_exclusion_regions
    except Exception:  # pragma: no cover - always importable in-app
        return _injury_text_regions(cleaned)
    resolved = get_exclusion_regions(cleaned)
    if resolved:
        return set(resolved)
    return _injury_text_regions(cleaned)


def _active_injury_regions(checkin: ReadinessCheckin, context: ReadinessContext) -> set[str]:
    """Regions of the athlete's currently active injuries (open + this check-in).

    The structured ``body_area`` is resolved authoritatively via
    ``_resolve_injury_regions``; free-text ``label``/``description`` are also
    scanned (whole-phrase, not substring) so a region named only in prose is
    still caught.
    """
    regions: set[str] = set()
    for injury in context.open_injuries:
        if _clean(injury.get("status")).lower() not in {"open", "monitoring"}:
            continue
        body_area = _clean(injury.get("body_area"))
        if body_area:
            regions |= _resolve_injury_regions(body_area)
        text = " ".join(_clean(injury.get(key)) for key in ("label", "description"))
        regions |= _injury_text_regions(text)
    if checkin.active_injury not in {"", "none"}:
        regions |= _resolve_injury_regions(checkin.active_injury)
    return regions


def _iter_session_mappings(session: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """The session mapping plus any nested block/exercise mappings that carry tags."""
    mappings: list[Mapping[str, Any]] = [session]
    for key in ("blocks", "exercises", "movements", "items"):
        nested = session.get(key)
        if isinstance(nested, Sequence) and not isinstance(nested, (str, bytes)):
            for item in nested:
                if isinstance(item, Mapping):
                    mappings.append(item)
                    for inner_key in ("exercises", "movements", "items"):
                        inner = item.get(inner_key)
                        if isinstance(inner, Sequence) and not isinstance(inner, (str, bytes)):
                            mappings.extend(m for m in inner if isinstance(m, Mapping))
    return mappings


# Fields that name an entry (its exercise/primer/block title). Deliberately
# excludes narrative fields (objective, coach_note, reason, display_text,
# primary_focus, emphasis) — those describe or review the session in prose and can
# mention a movement word ("review how they react to your jab") without the
# athlete physically throwing anything.
_ENTRY_NAME_FIELDS = ("title", "label", "name", "athlete_facing_label")
_NON_PHYSICAL_INSERT_CATEGORIES = {"tactical", "mental"}


def _is_non_physical_mapping(mapping: Mapping[str, Any]) -> bool:
    """True for a tactical/mental entry whose name must never drive a physical-load
    keyword match — a "Jab Cue Card" review is video/notes work, not a thrown jab."""
    if (mapping.get("mechanical_load_regions") or mapping.get("mechanical_risk_tags")
            or _mapping_structured_exposure(mapping, "contact_exposure") is True):
        return False
    for key in ("support_insert_category", "insert_category", "category"):
        if _clean(mapping.get(key)).lower() in _NON_PHYSICAL_INSERT_CATEGORIES:
            return True
    if _clean(mapping.get("block_type")).lower() == "mindset":
        from fightcamp.normalization import phrase_in_text
        names = " ".join(_clean(mapping.get(key)) for key in (*_ENTRY_NAME_FIELDS, "display_name")).lower()
        # A generic block label cannot erase physically loaded movement names.
        # Curated tactical/mental categories above retain their existing meaning.
        return not any(phrase_in_text(names, token) for tokens in _REGION_LOAD_KEYWORDS.values() for token in tokens)
    return False


def _physical_entry_name_text(session: Mapping[str, Any]) -> str:
    """Name-only text (title/label/name) from the session's physical entries.

    This is the ONLY text the movement-keyword fallback in
    ``_session_mechanical_load_regions`` may scan — see ``_ENTRY_NAME_FIELDS`` and
    ``_is_non_physical_mapping`` for why objective/coach_note/reason text and
    tactical/mental entries are excluded.
    """
    parts: list[str] = []
    for mapping in _iter_session_mappings(session):
        if _is_non_physical_mapping(mapping):
            continue
        for key in _ENTRY_NAME_FIELDS:
            value = mapping.get(key)
            if value:
                parts.append(_clean(value))
    return " ".join(parts).lower()


def _session_mechanical_load_regions(session: Mapping[str, Any] | None) -> set[str]:
    """Body regions a support session mechanically loads.

    Draws on three signals, most authoritative first: the structured
    ``mechanical_load_regions`` the gap-fill fillers emit, the bank items'
    ``mechanical_risk_tags``, and — as a fallback for content that only surfaces as
    a name — the movement wording in physical entries' names only (never
    objectives/notes/reasons, and never tactical/mental entries; see
    ``_physical_entry_name_text``).
    """
    if not isinstance(session, Mapping) or not session:
        return set()
    from fightcamp.normalization import phrase_in_text

    regions: set[str] = set()
    for mapping in _iter_session_mappings(session):
        declared = mapping.get("mechanical_load_regions")
        if isinstance(declared, Sequence) and not isinstance(declared, (str, bytes)):
            regions.update(_clean(region).lower() for region in declared if _clean(region))
        mech_tags = mapping.get("mechanical_risk_tags")
        if isinstance(mech_tags, Sequence) and not isinstance(mech_tags, (str, bytes)):
            for tag in mech_tags:
                regions.update(_MECH_TAG_REGIONS.get(_clean(tag).lower(), ()))
    physical_text = _physical_entry_name_text(session)
    if physical_text:
        for region, keywords in _REGION_LOAD_KEYWORDS.items():
            if any(phrase_in_text(physical_text, keyword) for keyword in keywords):
                regions.add(region)
    return regions


def _safe_filler_adjustment(
    checkin: ReadinessCheckin,
    context: ReadinessContext,
    session_risk: SessionRisk,
    phase: str,
    contact_sport: bool,
) -> ReadinessAdjustment:
    """A safe support / filler session is always allowed once red flags are clear.

    It is restorative low/zero-stress work, so neither an injury (exempted upstream)
    nor an accumulated fatigue soft-warning should reduce it — the athlete just does
    the easy session.

    The one exception: a low-stress session can still carry a filler or primer that
    mechanically loads the *injured* region (an explosive band row on a bruised
    shoulder, footwork on a sprained ankle, ...). Blanket-declaring that "safe to do
    around your injury" is exactly the failure this guard closes — when the session
    loads the active injury's region we downgrade to a targeted "protect the area"
    modify instead of the safe-session all-clear.
    """
    label = _first_active_open_injury_label(context)
    injured_regions = _active_injury_regions(checkin, context)
    loaded_regions = _session_mechanical_load_regions(context.today_session)
    if injured_regions & loaded_regions:
        injury_phrase = f"your {label}" if label else "the injured area"
        return ReadinessAdjustment(
            decision="modify",
            title="Protect the injured area.",
            reason=(
                f"This is mostly low-stress work, but part of it loads {injury_phrase}, "
                "which the check-in still flags as active."
            ),
            action=(
                "Do the rest of the session easy, but skip or replace any movement that "
                "loads the injured area, and stop anything that provokes it."
            ),
            triggers=_with_context_triggers(
                "support_session", session_risk=session_risk, phase=phase, contact_sport=contact_sport
            ),
            session_risk=session_risk,
        )
    has_signal = (
        bool(context.open_injuries)
        or checkin.active_injury != "none"
        or checkin.pain != "none"
    )
    if has_signal:
        reason = (
            f"This is low-stress recovery or skill work, so it is safe to do around your {label}."
            if label
            else "This is low-stress recovery or skill work, so it is safe to do today."
        )
        action = "Do the session as planned; keep it easy and stop anything that hurts."
    else:
        reason = "This is low-stress recovery or skill work."
        action = "Do the session as planned and keep it easy."
    return ReadinessAdjustment(
        decision="train_as_planned",
        title="Safe session today.",
        reason=reason,
        action=action,
        triggers=_with_context_triggers(
            "support_session", session_risk=session_risk, phase=phase, contact_sport=contact_sport
        ),
        session_risk=session_risk,
    )


# Each targeted removal is stated in full and generated from its structured
# restriction code. Existing athlete-facing action copy is never parsed to infer
# what was already removed; that would silently drop safety instructions when
# wording changes.
_CONTACT_RESTRICTION_INSTRUCTION = "Skip all contact work today, including sparring, clinch, and grappling."
# Why exposed work is restricted, keyed to the classifier's own reason code
# rather than assumed — an intact wound that cannot be kept covered is a
# different fact from an open one.
_SURFACE_RESTRICTION_REASONS: dict[str, str] = {
    "open_wound": "Your {label} is open, so {exposure} could reopen or contaminate it.",
    "open_not_coverable": (
        "Your {label} is open and can't be kept sealed, so {exposure} could reopen or contaminate it."
    ),
    "not_coverable": (
        "Your {label} can't be kept covered, so {exposure} could contaminate or reopen it."
    ),
    "worse_integrity_unknown": (
        "Your {label} got worse and the skin may be open, so remove {exposure} until it's checked."
    ),
}

_SURFACE_RESTRICTION_TARGETS: dict[SurfaceRestrictionCode, str] = {
    "remove_contact": "contact work",
    "remove_direct_impact": "direct-impact work",
    "protect_or_replace_friction": "repeated friction",
}


def _surface_restriction_codes(
    surface_class: str, exposure: SurfaceSessionExposure
) -> tuple[SurfaceRestrictionCode, ...]:
    restrictions: list[SurfaceRestrictionCode] = []
    if surface_class == "surface_no_contact":
        if exposure.contact_exposure:
            restrictions.append("remove_contact")
        if exposure.direct_impact_exposure:
            restrictions.append("remove_direct_impact")
        if exposure.friction_exposure:
            restrictions.append("protect_or_replace_friction")
    elif surface_class == "surface_local_restriction" and exposure.codes:
        restrictions.append("protect_or_replace_friction")
    return tuple(restrictions)


def _surface_restriction_instruction(
    code: SurfaceRestrictionCode, targets: Sequence[str]
) -> str:
    """Athlete-facing action generated from a restriction code and block IDs."""
    if code == "remove_contact":
        return _CONTACT_RESTRICTION_INSTRUCTION
    named = ", ".join(dict.fromkeys(targets))
    if code == "remove_direct_impact":
        target = f": {named}" if named else ""
        return f"Remove or replace only the direct-impact block(s) that expose the wound{target}."
    target = f" during {named}" if named else ""
    return (
        f"Protect the affected area from contact, impact, or repeated rubbing{target}; "
        "if it cannot stay securely covered, replace only that block."
    )


def _surface_restriction_target(codes: Sequence[SurfaceRestrictionCode]) -> str:
    targets = [_SURFACE_RESTRICTION_TARGETS[code] for code in codes]
    if len(targets) < 2:
        return targets[0] if targets else "the exposed work"
    return ", ".join(targets[:-1]) + f" and {targets[-1]}"


def _surface_restriction_title(codes: Sequence[SurfaceRestrictionCode]) -> str:
    if tuple(codes) == ("remove_contact",):
        return "Contact off, session on."
    if tuple(codes) == ("remove_direct_impact",):
        return "Impact work off, session on."
    if tuple(codes) == ("protect_or_replace_friction",):
        return "Protect the area, session on."
    return "Exposed work off, session on."


def _surface_safety_result(codes: Sequence[SurfaceRestrictionCode]) -> SafetyCheckResult:
    if len(codes) > 1:
        return "multiple_restrictions"
    if not codes:
        return "no_session_change"
    return {
        "remove_contact": "no_contact",
        "remove_direct_impact": "direct_impact_removed",
        "protect_or_replace_friction": "local_protection_only",
    }[codes[0]]


def _with_extra_instruction(action: str, instruction: str) -> str:
    """Append an instruction to the action, keeping what was already there.

    Additive on purpose: whatever the readiness signals already removed (rounds,
    conditioning, load) must survive, so restrictions accumulate rather than
    replace each other.
    """
    action = action.strip()
    if not action:
        return instruction
    if instruction in action:
        return action
    separator = " " if action.endswith((".", "!", "?")) else ". "
    return f"{action}{separator}{instruction}"


def _with_safety_check(adjustment: ReadinessAdjustment, result: str) -> ReadinessAdjustment:
    code = _safety_check_code("surface_injury", result)
    if code in adjustment.triggers:
        return adjustment
    return replace(adjustment, triggers=(*adjustment.triggers, code))


def _apply_surface_injury_policy(
    adjustment: ReadinessAdjustment, context: ReadinessContext
) -> ReadinessAdjustment:
    """Record — and where warranted, apply — the surface-injury routing.

    Stable skin injuries leave the decision exactly as the readiness signals set
    it and are recorded as a safety CHECK with the result ``no_session_change``,
    so the card can show that the blister was considered without implying it
    changed anything. Open / uncoverable wounds remove only the exposure that
    exists in today's work: interpersonal contact, direct impact, and/or repeated
    friction. The safe remainder of the session stays available.
    """
    from fightcamp.injury_registry import SURFACE_CLASS_RANK

    surface_found = False
    medical_review = False
    exposure_codes: list[SurfaceExposureCode] = []
    restriction_targets: dict[SurfaceRestrictionCode, list[str]] = {
        "remove_contact": [],
        "remove_direct_impact": [],
        "protect_or_replace_friction": [],
    }
    restricted_injuries: list[
        tuple[str, str, str, tuple[SurfaceRestrictionCode, ...]]
    ] = []

    for injury in _active_open_injuries(context):
        assessment = _surface_assessment(injury)
        if not assessment.is_surface:
            continue
        surface_found = True
        exposure = _session_surface_exposure(context.today_session, injury)
        for code in exposure.codes:
            _append_unique(exposure_codes, code)
        if assessment.classification == "surface_medical_review":
            medical_review = True
            continue
        injury_restrictions = _surface_restriction_codes(
            assessment.classification, exposure
        )
        if not injury_restrictions:
            continue
        restricted_injuries.append(
            (
                assessment.classification,
                assessment.reason,
                _injury_label_of(injury),
                injury_restrictions,
            )
        )
        for code in injury_restrictions:
            code_targets = exposure.targets_for(code)
            if (
                assessment.classification == "surface_local_restriction"
                and code == "protect_or_replace_friction"
            ):
                code_targets = (
                    *exposure.contact_targets,
                    *exposure.direct_impact_targets,
                    *exposure.friction_targets,
                )
            for target in code_targets:
                _append_unique(restriction_targets[code], target)

    if not surface_found:
        return adjustment
    exposure_triggers = tuple(
        f"{SURFACE_EXPOSURE_PREFIX}{code}" for code in exposure_codes
    )
    adjustment = replace(
        adjustment,
        triggers=tuple(dict.fromkeys([*adjustment.triggers, *exposure_triggers])),
    )
    decision = adjustment.decision
    title = adjustment.title
    reason = adjustment.reason
    action = adjustment.action
    triggers = list(adjustment.triggers)
    restriction_codes = tuple(
        code
        for code in (
            "remove_contact",
            "remove_direct_impact",
            "protect_or_replace_friction",
        )
        if restriction_targets[code]
    )
    result: SafetyCheckResult = (
        "medical_review" if medical_review else _surface_safety_result(restriction_codes)
    )

    if restriction_codes:
        no_contact_injuries = [
            item for item in restricted_injuries if item[0] == "surface_no_contact"
        ]
        if no_contact_injuries:
            # The strongest existing decision stands: a wound can raise the
            # decision but never soften one the readiness signals already set.
            decision = _more_conservative(decision, "modify")
            if adjustment.decision == "train_as_planned":
                # Nothing else was restricting today, so the wound owns the copy.
                title = _surface_restriction_title(restriction_codes)
                _surface_class, reason_code, label, injury_codes = max(
                    no_contact_injuries,
                    key=lambda item: SURFACE_CLASS_RANK[item[0]],
                )
                natural = _natural_injury_label(label or "skin injury")
                reason = _SURFACE_RESTRICTION_REASONS.get(
                    reason_code, _SURFACE_RESTRICTION_REASONS["open_wound"]
                ).format(
                    label=natural,
                    exposure=_surface_restriction_target(injury_codes),
                )
        for code in restriction_codes:
            action = _with_extra_instruction(
                action,
                _surface_restriction_instruction(code, restriction_targets[code]),
            )
            _append_unique(triggers, f"{SURFACE_RESTRICTION_PREFIX}{code}")
    updated = replace(
        adjustment,
        decision=decision,
        title=title,
        reason=reason,
        action=action,
        triggers=tuple(dict.fromkeys(triggers)),
    )
    return _with_safety_check(updated, result)


def build_readiness_adjustment(
    checkin: ReadinessCheckin,
    context: ReadinessContext | None = None,
) -> ReadinessAdjustment:
    """The readiness decision, tagged with how much data it rests on.

    Thin wrapper over :func:`_resolve_readiness_adjustment` so the completeness
    codes are appended once, on every path. The inner function returns early in
    several places (red flags, safe fillers, injury floors) and each of those
    decisions rests on data of a different thickness, so tagging inside it would
    mean remembering to tag five separate returns.
    """
    context = context or ReadinessContext()
    adjustment = _resolve_readiness_adjustment(checkin, context)
    # Surface (skin) routing is applied once, here, on whatever the readiness
    # signals produced — so every return path inside the resolver records the
    # same structured safety check.
    adjustment = _apply_surface_injury_policy(adjustment, context)
    if _is_self_sufficient(adjustment.triggers):
        return adjustment
    completeness = _completeness_triggers(context)
    if not completeness:
        return adjustment
    merged = tuple(dict.fromkeys([*adjustment.triggers, *completeness]))
    return replace(adjustment, triggers=merged)


# Data-thinness codes. These say nothing about the athlete: they record that the
# decision was made from less than the usual amount of data, which is what the
# card's confidence band reports. A failed READ is a different thing and is
# tracked separately (``context_degraded`` / ``context_unavailable`` in
# api/services/readiness_failsafe.py).
SPARSE_HISTORY = "sparse_history"
SESSION_UNRESOLVED = "session_unresolved"

# Signals that decide the day on their own. A red-flag symptom, a worsening or
# severe injury, or high pain is a stop whatever the history says, so thin data
# takes nothing away from it. Tagging these anyway produced the worst reading on
# the card: a new athlete reporting sharp pain saw "STOP TODAY" next to a lowered
# band, which says the stop is uncertain when it is the most certain call the
# engine makes.
_SELF_SUFFICIENT_TRIGGERS = frozenset(
    {
        "red_flag",
        "active_injury_worse",
        "pain_high",
        "injury_hold",
        "recent_head_impact",
        # An infected / bleeding wound is a medical fact, not a readiness trend:
        # no amount of history would change the call, so thin data takes nothing
        # away from it.
        "surface_injury_medical_review",
        *_SAFETY_FLAG_LABELS,
    }
)


def _is_self_sufficient(triggers: Sequence[str]) -> bool:
    """True when the decision rests on a signal that needs no history to stand."""
    return any(str(trigger).strip() in _SELF_SUFFICIENT_TRIGGERS for trigger in triggers)


# Camp context raises the decision one level, but only where being wrong is
# expensive. The calendar is not what makes a day risky: exposure is. A poor
# night before technical drilling in fight week is still a reduced session, while
# the same night before hard sparring, or before a session we cannot grade at
# all, is not worth guessing on.
_ESCALATED: dict[RecommendationDecision, RecommendationDecision] = {
    "train_as_planned": "modify",
    "modify": "pull_back",
}
_ELEVATED_STAKES_PHASES = frozenset({"TAPER", "REINTEGRATION"})
# Exposure we cannot afford to be wrong about: known-hard work, or work we could
# not resolve well enough to grade.
_COSTLY_EXPOSURE: frozenset[SessionRisk] = frozenset({"high", "unknown"})
# Inside this many days of competition, any real signal is worth protecting
# against regardless of what today's session looks like.
_IMMINENT_COMPETITION_DAYS = 1


def _escalate_for_stakes(
    decision: RecommendationDecision,
    *,
    has_signal: bool,
    session_risk: SessionRisk,
    phase: str,
    fight_week: bool,
    days_until_fight: int | None,
) -> RecommendationDecision:
    """Raise the decision one level when the cost of being wrong is high.

    Requires a real signal. Context on its own never means something is wrong,
    so a clean check-in in fight week stays exactly where the signals left it.
    """
    if not has_signal or decision not in _ESCALATED:
        return decision
    imminent = (
        days_until_fight is not None and 0 <= days_until_fight <= _IMMINENT_COMPETITION_DAYS
    )
    elevated = fight_week or phase in _ELEVATED_STAKES_PHASES
    if imminent or (elevated and session_risk in _COSTLY_EXPOSURE):
        return _ESCALATED[decision]
    return decision


def _stakes_clause(session_risk: SessionRisk, *, fight_week: bool, phase: str) -> str:
    """One short sentence naming why the call was set more cautiously."""
    when = "Fight week" if fight_week else ("Taper" if phase == "TAPER" else "The return phase")
    if session_risk == "unknown":
        return f"{when} and an unconfirmed session mean we're taking the safer option."
    return f"{when} and hard work planned mean we're taking the safer option."


def _completeness_triggers(context: ReadinessContext) -> tuple[str, ...]:
    """Codes recording which usual inputs this decision did NOT have.

    Two cases, both of which leave a decision resting on today's check-in alone:
    no prior check-in inside the recency window (a new athlete, or one who has
    not logged in days), and no resolvable session for today (so exposure could
    not be graded).
    """
    codes: list[str] = []
    if not _prior_unique_checkins(context):
        codes.append(SPARSE_HISTORY)
    if classify_session_risk(context.today_session) == "unknown":
        codes.append(SESSION_UNRESOLVED)
    return tuple(codes)


def _resolve_readiness_adjustment(
    checkin: ReadinessCheckin,
    context: ReadinessContext,
) -> ReadinessAdjustment:
    phase = _normalize_phase(context.phase or checkin.phase)
    session_risk = classify_session_risk(context.today_session)
    session_modality = classify_session_modality(context.today_session)
    contact_sport = _is_combat_contact_sport(context)
    # A low-cost support / filler session (mental cue work, breathing/sleep reset,
    # mobility or rehab touch) is exempt from injury-driven blocks — it is the safe
    # work an injury STOP itself recommends.
    support_session = is_support_session(context.today_session)
    risk = _risk_adjustment(checkin, context, session_risk, phase, support_session=support_session)
    if risk:
        return risk

    # A safe support / filler session is always allowed once red flags are clear: it
    # is restorative, so neither an injury (exempted above) nor a fatigue soft-warning
    # should reduce it. Return the "safe session" adjustment and skip the injury floor
    # and the soft-warning fatigue logic entirely.
    if support_session:
        return _safe_filler_adjustment(checkin, context, session_risk, phase, contact_sport)

    # Type-aware injury floor: a moderate head-neck / structural / rib / tendon /
    # joint injury restricts by exposure even when it is not flagged "worse". A
    # pull-back floor is terminal; a modify floor raises the soft-warning decision.
    injury_floor, injury_label, injury_tier, injury_id = _context_injury_floor(
        context, session_risk
    )
    if injury_floor == "pull_back":
        return _injury_floor_pull_back(
            injury_tier,
            injury_label,
            injury_id,
            session_risk=session_risk,
            phase=phase,
            contact_sport=contact_sport,
        )

    fight_week = _is_fight_week(context)
    repeated_poor = _recent_poor_readiness_count(checkin, context) >= 3
    soft_warnings = _collect_soft_warnings(
        checkin=checkin,
        context=context,
        session_risk=session_risk,
        phase=phase,
        repeated_poor=repeated_poor,
        fight_week=fight_week,
    )

    decision, title, reason, action = _soft_warning_message(
        soft_warnings.signals,
        session_risk=session_risk,
        phase=phase,
        fight_week=fight_week,
        modality=session_modality,
    )

    # A pain signal before hard combat work is a pull-back, not a modify: the modify
    # copy already tells the athlete to skip the entire session, so the state must
    # match the action (fixes the amber-state / stop-action contradiction). Only
    # promote when the soft-warning stack has not already pulled back, so the
    # richer "several warnings" copy is preserved.
    if decision != "pull_back" and _has_pain_warning(soft_warnings.signals) and session_risk == "high":
        decision = "pull_back"
        title = "Pull back today."
        reason = (
            "Pain is getting worse, so hard combat work is not safe today."
            if "pain_worsening_trend" in soft_warnings.signals
            else "Pain before hard combat work is not safe today."
        )
        action = "Skip sparring and hard work; use recovery, rehab, or light mobility instead."

    # Poor sleep before hard, live contact is a pull-back, not a modify, in ANY
    # phase: reaction time and defensive sharpness both fall with poor sleep, and
    # in hard sparring an opponent is throwing hard shots regardless. Technical /
    # light / controlled / reduced-dose sparring is NOT hard contact and stays a
    # modify, as does hard non-contact work (heavy S&C, conditioning, bag work) —
    # both are athlete- or coach-controlled — unless pain or other signals stack
    # it up through the aggregation above. Camp phase deliberately has no say
    # here; fight week / taper still act only through _escalate_for_stakes.
    if (
        decision != "pull_back"
        and checkin.sleep == "poor"
        and _is_hard_live_contact(context.today_session, session_risk)
    ):
        decision = "pull_back"
        title = "Pull back today."
        reason = "Poor sleep before hard sparring raises injury risk too much today."
        action = "Skip sparring and hard contact; keep it to technical, controlled, or recovery work."

    # Raise a clean/soft decision to the injury modify-floor, and never tell an
    # athlete carrying an open injury that their "check is clear".
    if injury_floor == "modify" and decision == "train_as_planned":
        decision = "modify"
        title = "Load controlled."
        # Named once, in plain words: "Your right achilles tendonitis limits ...".
        injury_phrase = _natural_injury_label(injury_label) if injury_label else "injury"
        reason = f"Your {injury_phrase} limits hard combat work today."
        action = "Keep it controlled: skip sparring, clinch pressure, hard bag work, and all-out rounds."
    elif decision == "train_as_planned":
        green_injury = _first_active_open_injury(context)
        green_label = _first_active_open_injury_label(context)
        if green_injury is not None and green_label:
            natural_label = _natural_injury_label(green_label)
            title = "Train around it."
            reason = f"Your check-in is clear, with the {natural_label} still being tracked."
            action = _green_injury_action(green_injury, green_label)

    # Context escalation, last, so it acts on the decision the signals produced
    # rather than pretending to be one of them.
    escalated = _escalate_for_stakes(
        decision,
        has_signal=bool(soft_warnings.signals),
        session_risk=session_risk,
        phase=phase,
        fight_week=fight_week,
        days_until_fight=_days_until_fight(context, context.training_day),
    )
    if escalated != decision:
        decision = escalated
        stakes = _stakes_clause(session_risk, fight_week=fight_week, phase=phase)
        reason = f"{reason} {stakes}" if reason else stakes
        if decision == "pull_back":
            title = "Pull back today."
            action = _for_modality(
                session_modality,
                strength="Skip heavy loading today. Use recovery or light mobility instead.",
                mixed="Skip hard combat work and heavy loading today. Use recovery or light mobility instead.",
                default="Skip hard combat work today. Use recovery or light mobility instead.",
            )

    triggers = list(soft_warnings.triggers)
    if injury_floor == "modify" and "active_injury_restriction" not in triggers:
        triggers.append("active_injury_restriction")
        if injury_id:
            triggers.append(f"active_injury_restriction:{injury_id}")
    if fight_week and not soft_warnings.signals:
        triggers.append("fight_week")

    if (
        contact_sport
        and session_modality != "strength"
        and session_risk == "high"
        and decision == "modify"
        and "contact_sport" not in triggers
        # Skip when the action already tells the athlete to drop contact work
        # ("Skip sparring…", "No sparring…"): appending the suffix there restated
        # the same instruction in a second clause.
        and not any(term in action.lower() for term in ("sparring", "contact"))
    ):
        action = action.rstrip(".") + " and do not add extra contact rounds."

    return ReadinessAdjustment(
        decision=decision,
        title=title,
        reason=reason,
        action=action,
        triggers=_with_context_triggers(
            *triggers,
            session_risk=session_risk,
            phase=phase,
            contact_sport=contact_sport,
        ),
        session_risk=session_risk,
    )


# ---------------------------------------------------------------------------
# Athlete-facing explanation ("what moved this", "what we used")
#
# The engine already records WHY it decided, as trigger codes. These turn that
# record into the short athlete-facing lists the Today decision card shows, so
# the card explains itself from the same data the decision was made from and can
# never drift from it.
#
# The lists are split by the ROLE each code played, because a flat list made
# "Fight week" a peer of "High pain". A trigger is something about the athlete
# that changed. Context is the camp around it. They are not the same kind of
# thing and must not read as though they were.
#
# Triggers are worded as CONTRIBUTORS, not causes. The engine records which
# signals were present when it decided; it does not establish that any one of
# them caused the change, and the copy must not imply that it did.
# ---------------------------------------------------------------------------

# Code -> short label. Codes absent from both maps are internal markers (phase_*,
# contact_sport, low/medium session risk) or generic umbrellas (red_flag) that
# say nothing specific to an athlete, so they never render.
_TRIGGER_LABELS: dict[str, str] = {
    # Red-flag symptoms.
    "sharp_pain": "Sharp pain",
    "instability": "Joint feels unstable",
    "swelling": "Swelling",
    "neurological_symptoms": "Head or nerve symptoms",
    "illness_symptoms": "Feeling unwell",
    "cannot_warm_into_movement": "Can't warm up",
    "worse_next_day_pain": "Pain worse next day",
    "recent_head_impact": "Head impact reported",
    # Injury state.
    "active_injury_worse": "Injury getting worse",
    "active_injury_restriction": "Active injury",
    "tracked_injury_high_risk_session": "Active injury",
    # Surface (skin) injuries appear here ONLY when they actually changed the
    # recommendation. The stable case is a safety check, not a cause.
    "surface_restriction:remove_contact": "Open skin injury",
    "surface_restriction:remove_direct_impact": "Open skin injury",
    "surface_injury_medical_review": "Skin injury needs review",
    # Today's check-in.
    "pain_high": "High pain",
    "manageable_pain": "Manageable pain",
    "poor_sleep": "Poor sleep",
    "flat_body": "Feeling flat",
    # Accumulated history.
    "poor_sleep_3_day_streak": "Poor sleep for 3 days",
    "flat_body_3_day_streak": "Feeling flat for 3 days",
    "pain_3_day_streak": "Pain for 3 days",
    "pain_worsening_trend": "Pain getting worse",
    "repeated_poor_readiness": "Low readiness lately",
    "recent_hard_session": "Recent hard session",
    "recent_hard_load_plus_poor_today": "Heavy recent load",
    # Degraded safety context. Named plainly so a held-back athlete can see the
    # hold came from missing data, not from their own readiness.
    "context_degraded": "Recent history incomplete",
    "context_unavailable": "Safety history unavailable",
}

# The camp around the decision. None of these say anything is wrong with the
# athlete, so none of them belong in the trigger list.
_CONTEXT_LABELS: dict[str, str] = {
    "fight_week": "Fight week",
    "taper_poor_readiness": "Taper phase",
    "reintegration_poor_readiness": "Return phase",
    # Today's planned work. Only the high tier is worth naming: a low or medium
    # session did not change how cautious the call had to be.
    "session_risk_high": "Hard session planned",
}

# Fight week and taper describe the same camp context on a day that is both, so
# the CONTEXT row collapses them into ONE chip rather than two that read as
# separate reasons to be cautious. Taper can run longer than a week, so each code
# still stands alone when only it fired (taper-only -> "Taper phase",
# fight-week-only -> "Fight week"). The decision math never double-counted them —
# _escalate_for_stakes already OR-gates the pair into a single escalation — so
# this is purely how the one shared context is shown.
_FIGHT_WEEK_TAPER_CODES = frozenset({"fight_week", "taper_poor_readiness"})
_FIGHT_WEEK_TAPER_MERGED = "__fight_week_taper__"
_FIGHT_WEEK_TAPER_LABEL = "Fight week / taper"

# When both codes fire, the first is fully covered by the second and would read
# as the same thing twice ("Poor sleep" next to "Poor sleep for 3 days").
_CONTRIBUTOR_SUPERSEDED_BY: tuple[tuple[str, str], ...] = (
    ("poor_sleep", "poor_sleep_3_day_streak"),
    ("flat_body", "flat_body_3_day_streak"),
    ("manageable_pain", "pain_3_day_streak"),
    ("manageable_pain", "pain_worsening_trend"),
    ("pain_3_day_streak", "pain_worsening_trend"),
    ("recent_hard_session", "recent_hard_load_plus_poor_today"),
)

# How many contributors the card shows. The report's "top contributors", not a
# full audit trail: three is what an athlete reads before training.
MAX_CONTRIBUTORS = 3


def _labels_from(
    triggers: Sequence[str], labels_by_code: dict[str, str], *, limit: int
) -> tuple[str, ...]:
    """Athlete-facing labels for one role, in the engine's own trigger order.

    Trigger order is decision order (most decisive first), so the cap keeps what
    mattered most. Codes covered by a stronger co-occurring signal are dropped,
    and labels are de-duplicated so two codes sharing one label ("Active injury")
    render once.
    """
    if limit <= 0:
        return ()

    present = {str(trigger).strip() for trigger in triggers if str(trigger).strip()}
    superseded = {weaker for weaker, stronger in _CONTRIBUTOR_SUPERSEDED_BY if stronger in present}

    labels: list[str] = []
    for trigger in triggers:
        code = str(trigger).strip()
        if code in superseded:
            continue
        label = labels_by_code.get(code)
        if label and label not in labels:
            labels.append(label)
        if len(labels) >= limit:
            break
    return tuple(labels)


def trigger_labels(
    triggers: Sequence[str], *, limit: int = MAX_CONTRIBUTORS
) -> tuple[str, ...]:
    """What changed about the athlete: the signals that set the decision."""
    return _labels_from(triggers, _TRIGGER_LABELS, limit=limit)


def context_labels(
    triggers: Sequence[str], *, limit: int = MAX_CONTRIBUTORS
) -> tuple[str, ...]:
    """The camp around the decision: what made it more or less cautious.

    Never a claim that anything is wrong. Being in taper is a plan, not a
    symptom, and this list exists so it can be shown without being mistaken for
    one.

    On a day that is both fight week and taper the two codes collapse to a single
    "Fight week / taper" chip, placed where fight week would have rendered, so the
    one shared camp context is never shown twice.
    """
    present = {str(trigger).strip() for trigger in triggers if str(trigger).strip()}
    if not _FIGHT_WEEK_TAPER_CODES <= present:
        return _labels_from(triggers, _CONTEXT_LABELS, limit=limit)
    merged: list[str] = []
    for trigger in triggers:
        if str(trigger).strip() in _FIGHT_WEEK_TAPER_CODES:
            if _FIGHT_WEEK_TAPER_MERGED not in merged:
                merged.append(_FIGHT_WEEK_TAPER_MERGED)
            continue
        merged.append(trigger)
    labels_by_code = {**_CONTEXT_LABELS, _FIGHT_WEEK_TAPER_MERGED: _FIGHT_WEEK_TAPER_LABEL}
    return _labels_from(merged, labels_by_code, limit=limit)


# ---------------------------------------------------------------------------
# Safety checks: the third role, alongside causal triggers and context modifiers.
#
# A safety check is something the engine LOOKED AT and cleared (or restricted
# narrowly). A stable blister belongs here — it was assessed and changed nothing
# — and must never appear as a cause of a reduced session. Emitted structured so
# no client has to read prose to tell the difference.
# ---------------------------------------------------------------------------

_SAFETY_CHECK_LABELS: dict[str, str] = {"surface_injury": "Skin injury"}

_SAFETY_CHECK_RESULT_LABELS: dict[str, str] = {
    "no_session_change": "No session change",
    "local_protection_only": "Keep it covered",
    "no_contact": "No contact today",
    "direct_impact_removed": "Impact work removed",
    "multiple_restrictions": "Targeted work removed",
    "medical_review": "Needs checking",
}


def _structured_surface_codes(triggers: Sequence[str], prefix: str) -> tuple[str, ...]:
    return tuple(
        dict.fromkeys(
            raw[len(prefix) :]
            for trigger in triggers
            if (raw := str(trigger).strip()).startswith(prefix) and raw[len(prefix) :]
        )
    )


def surface_exposure_codes(triggers: Sequence[str]) -> tuple[str, ...]:
    """Structured session exposure categories recorded on the decision."""
    return _structured_surface_codes(triggers, SURFACE_EXPOSURE_PREFIX)


def surface_restriction_codes(triggers: Sequence[str]) -> tuple[str, ...]:
    """Structured targeted restrictions applied to the session."""
    return _structured_surface_codes(triggers, SURFACE_RESTRICTION_PREFIX)


def safety_checks(triggers: Sequence[str]) -> tuple[dict[str, str], ...]:
    """Structured safety checks recorded on this decision.

    Each entry is ``{"code", "label", "result", "result_label"}``. The strongest
    result per code wins, so one skin injury never renders twice.
    """
    by_code: dict[str, dict[str, str]] = {}
    ranking = list(_SAFETY_CHECK_RESULT_LABELS)
    for trigger in triggers:
        raw = str(trigger).strip()
        if not raw.startswith(SAFETY_CHECK_PREFIX):
            continue
        parts = raw[len(SAFETY_CHECK_PREFIX) :].split(":", 1)
        if len(parts) != 2:
            continue
        code, result = parts[0].strip(), parts[1].strip()
        if not code or result not in _SAFETY_CHECK_RESULT_LABELS:
            continue
        current = by_code.get(code)
        if current is not None and ranking.index(current["result"]) >= ranking.index(result):
            continue
        by_code[code] = {
            "code": code,
            "label": _SAFETY_CHECK_LABELS.get(code, code.replace("_", " ").capitalize()),
            "result": result,
            "result_label": _SAFETY_CHECK_RESULT_LABELS[result],
        }
    return tuple(by_code.values())


def explanation_metadata(
    triggers: Sequence[str], *, limit: int = MAX_CONTRIBUTORS
) -> dict[str, Any]:
    """The decision's explanation, split by the role each part played.

    ``causal_triggers`` changed the recommendation, ``safety_checks`` were
    assessed (and mostly cleared), ``context_modifiers`` are the camp around it.
    """
    return {
        "causal_triggers": list(trigger_labels(triggers, limit=limit)),
        "safety_checks": [dict(check) for check in safety_checks(triggers)],
        "context_modifiers": list(context_labels(triggers, limit=limit)),
        "surface_exposures": list(surface_exposure_codes(triggers)),
        "surface_restrictions": list(surface_restriction_codes(triggers)),
    }


# Which inputs a trigger proves were actually read. Keyed to the source line the
# athlete sees, so the card never claims to have used data it did not have.
_HISTORY_CHECKIN_TRIGGERS = frozenset(
    {
        "poor_sleep_3_day_streak",
        "flat_body_3_day_streak",
        "pain_3_day_streak",
        "pain_worsening_trend",
        "repeated_poor_readiness",
    }
)
_RECENT_SESSION_TRIGGERS = frozenset({"recent_hard_session", "recent_hard_load_plus_poor_today"})
_INJURY_TRIGGERS = frozenset(
    {
        "active_injury_worse",
        "active_injury_restriction",
        "tracked_injury_high_risk_session",
        # A surface injury names the injury source only when it actually acted:
        # each of these is emitted at the point the wound changed the
        # recommendation, so a stable blister — or an open one on a day with no
        # matching exposure — never reaches this set.
        "surface_restriction:protect_or_replace_friction",
        "surface_restriction:remove_contact",
        "surface_restriction:remove_direct_impact",
        "surface_injury_medical_review",
    }
)
_PHASE_TRIGGERS = frozenset({"taper_poor_readiness", "reintegration_poor_readiness", "fight_week"})
_SESSION_RISK_TRIGGERS = frozenset({"session_risk_low", "session_risk_medium", "session_risk_high"})


def decision_sources(triggers: Sequence[str]) -> tuple[str, ...]:
    """The inputs behind a decision, for the card's "Based on" line.

    Every input UNLXCK holds today is athlete-reported, so this is a short honest
    provenance list rather than a device audit. A source is named only when the
    decision actually consulted it: a signal that fired proves the data was read,
    and a degraded-context hold names nothing beyond today's check-in because the
    history is exactly what failed to load.

    Injuries are read from the trigger codes alone, never from the fact that an
    injury is open. Having a tracked injury is not the same as the decision
    resting on it: the injury codes fire exactly when an injury ACTED (it
    restricted, held, or removed contact), which is the only thing this line
    claims.
    """
    codes = {str(trigger).strip() for trigger in triggers if str(trigger).strip()}
    # An injury hold supersedes the daily readiness copy and fires whether or not
    # the athlete has checked in today, so it rests on the tracked injury alone.
    if "injury_hold" in codes:
        return ("your tracked injuries",)
    sources = ["today's check-in"]
    if codes & _HISTORY_CHECKIN_TRIGGERS:
        sources.append("your last few check-ins")
    if codes & _RECENT_SESSION_TRIGGERS:
        sources.append("your recent sessions")
    if codes & _INJURY_TRIGGERS:
        sources.append("your tracked injuries")
    if codes & _SESSION_RISK_TRIGGERS:
        sources.append("today's planned session")
    if codes & _PHASE_TRIGGERS:
        sources.append("your camp phase")
    return tuple(sources)


# ---------------------------------------------------------------------------
# Confidence band, shown to the athlete as "Data coverage"
#
# This reports DATA COMPLETENESS, not predictive accuracy. It answers "how much
# did this call have to go on", which the engine knows for certain, and not "how
# likely is this call to be right", which would need outcome data the product
# does not yet collect. The athlete-facing label says coverage for exactly that
# reason; calling it confidence invited the opposite reading. The copy keeps the
# distinction too: a band below high always names the missing input rather than
# hedging vaguely.
#
# Three bands rather than a percentage. A number implies a calibration that does
# not exist behind it, and reads as false precision to an athlete deciding
# whether to spar.
# ---------------------------------------------------------------------------

ConfidenceBand = Literal["high", "moderate", "low"]

# Code -> what was missing, in the athlete's words. Ordered by how much it costs
# the decision, strongest first, since the qualifier line names one reason only.
#
# A FAILED READ always outranks the thinness it causes. When a history read
# fails, the engine also sees no history and tags it as sparse; reporting the
# thinness would tell the athlete their history is missing when it exists and
# could not be loaded, and would point them at a fix that cannot work.
# Within a severity level the SPECIFIC code is listed before its umbrella, so the
# line names the read that actually failed and falls back to the general wording
# only when nothing more precise is known.
# A read that FAILED, held as the thing that failed rather than a whole sentence,
# because it has to be said two ways. When the decision is being made now, the
# data could not be loaded. When an existing decision is being re-checked, the
# data loaded fine at the time and could not be REFRESHED, which is a different
# thing and must not read as "you don't have any".
_CONFIDENCE_GAP_SUBJECTS: tuple[tuple[str, str], ...] = (
    ("injury_context_unavailable", "your injury history"),
    ("session_unavailable", "today's session"),
    ("context_unavailable", "your training and injury history"),
    ("checkins_unavailable", "your recent check-ins"),
    ("completions_unavailable", "your recent sessions"),
    ("intake_unavailable", "part of your profile"),
    ("sparring_unavailable", "your recent sparring reports"),
    ("context_degraded", "some of your recent history"),
)

# Data that is simply THIN rather than unreadable. Nothing failed, so there is no
# refreshing to talk about and these only ever read one way.
_CONFIDENCE_THINNESS_GAPS: tuple[tuple[str, str], ...] = (
    ("session_unresolved", "today's session isn't resolved yet"),
    (SPARSE_HISTORY, "this is based on today's check-in alone, with no recent days to compare"),
)

# Anything that means a safety read failed outright.
_LOW_CONFIDENCE_TRIGGERS = frozenset(
    {"context_unavailable", "injury_context_unavailable", "session_unavailable"}
)
_MODERATE_CONFIDENCE_TRIGGERS = frozenset(
    {
        "context_degraded",
        "checkins_unavailable",
        "completions_unavailable",
        "intake_unavailable",
        "sparring_unavailable",
        "session_unresolved",
        SPARSE_HISTORY,
    }
)


def confidence_band(triggers: Sequence[str]) -> ConfidenceBand:
    """How much data this decision rests on, as a three-way band."""
    codes = {str(trigger).strip() for trigger in triggers if str(trigger).strip()}
    if codes & _LOW_CONFIDENCE_TRIGGERS:
        return "low"
    if codes & _MODERATE_CONFIDENCE_TRIGGERS:
        return "moderate"
    return "high"


def confidence_note(triggers: Sequence[str], *, re_check: bool = False) -> str:
    """One line naming what was missing, or "" when nothing was.

    Naming the specific gap is the whole point. A band on its own tells an
    athlete nothing they can act on; "no recent days to compare" tells them that
    checking in tomorrow fixes it.

    ``re_check`` is for an EXISTING decision being re-verified, where the data
    was there when the call was made and only the re-read failed. Saying it
    "couldn't be loaded" there reads as though the athlete has no history, and
    sits flatly against the card's own "based on your last few check-ins".
    """
    codes = {str(trigger).strip() for trigger in triggers if str(trigger).strip()}
    for code, subject in _CONFIDENCE_GAP_SUBJECTS:
        if code in codes:
            if re_check:
                return f"We couldn't refresh {subject} just now."
            return f"Less to go on today: we couldn't load {subject}."
    for code, gap in _CONFIDENCE_THINNESS_GAPS:
        if code in codes:
            return f"Less to go on today: {gap}."
    return ""
