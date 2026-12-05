from __future__ import annotations

from functools import wraps
from typing import Any, Iterable

from .bank_authority import original_bank_entries
from .late_camp_role_morph import loaded_work_permitted
from .late_selector_windows import late_window_allowed


_CANONICAL_PHASES = ("GPP", "SPP", "TAPER")

PLANNER_AUTHORITY_BLOCKER_CODES = frozenset(
    {
        "selected_exercise_phase_unresolved",
        "selected_exercise_phase_ineligible",
        "selected_exercise_late_window_ineligible",
        "selected_loaded_exercise_forbidden",
        "late_physical_role_missing_assignment",
    }
)

# The blocker above means "we cannot explain why this day is empty", which is a
# corrupt or incomplete pipeline state. One narrow case is different: an
# allocator role the existing policy marks OPTIONAL (``required`` False), whose
# selection was genuinely exhausted because governance rejected every candidate
# it considered. Holding an otherwise-valid plan for that strands the whole plan
# over a day that was legitimately left empty. It is reported under its own code,
# carrying the same rejection diagnostics, and is deliberately absent from
# PLANNER_AUTHORITY_BLOCKER_CODES.
#
# Everything else still blocks: required exposures (strength touch, alactic
# sharpness, neural primer, freshness), roles carrying no ``required`` verdict at
# all, and any absence governance cannot account for.
LATE_PHYSICAL_ROLE_SAFE_OMISSION_CODE = "late_physical_role_safely_omitted"

# Only a plan that SCHEDULED something unsafe is worth withholding from the
# athlete. The four codes below each describe exactly that: an exercise placed
# outside its permitted phase or late window, loaded work on a no-load day, or a
# dated exercise that cannot be mapped to a phase at all.
#
# A missing exposure is not in that class. An empty D-11, or a speed touch that
# found no legal candidate, leaves the rest of the plan correct and safe; holding
# the whole plan over it helps nobody and buries the real signal. Those findings
# still travel to the admin review surface -- they are simply not a reason to
# withhold an otherwise valid plan. This keeps the deliberate Stage-2 release
# policy ("validators are observational once usable plan text exists") intact for
# everything except genuinely unsafe output.
AUTHORITY_RELEASE_HOLD_CODES = frozenset(
    (PLANNER_AUTHORITY_BLOCKER_CODES - {"late_physical_role_missing_assignment"})
    | {"open_programme_render_mismatch"}
)
_AUTHORITY_ADMIN_FLAG_CODES = frozenset(
    PLANNER_AUTHORITY_BLOCKER_CODES - AUTHORITY_RELEASE_HOLD_CODES
)

_ASSIGNMENT_REJECTION_KEYS = (
    "phase_window_rejected",
    "sport_rejected",
    "day_safety_rejected",
)


def _selection_was_exhausted(role: dict[str, Any]) -> bool:
    """True when governance recorded rejecting every candidate it considered.

    The assignment list is empty by the time this is asked, so any recorded
    rejection means nothing survived. No recorded rejection means no candidate
    was ever considered, which is a pipeline failure rather than an explanation.
    """
    diagnostics = role.get("late_assignment_diagnostics")
    if not isinstance(diagnostics, dict):
        return False
    for key in _ASSIGNMENT_REJECTION_KEYS:
        try:
            if int(diagnostics.get(key) or 0) > 0:
                return True
        except (TypeError, ValueError):
            continue
    return False


def _is_safely_omittable_role(role: dict[str, Any]) -> bool:
    """Optional by the allocator's own policy, and genuinely out of candidates."""
    return role.get("required") is False and _selection_was_exhausted(role)


# Clearly external-loaded strength equipment. This intentionally does not include
# bands: late-camp support work may legitimately use light band resistance even
# when loaded lifting is disabled.
_LOADED_STRENGTH_EQUIPMENT = frozenset(
    {
        "barbell",
        "dumbbell",
        "dumbbells",
        "kettlebell",
        "kettlebells",
        "trap_bar",
        "trap bar",
        "landmine",
        "sandbag",
        "log",
        "atlas_stone",
        "atlas stone",
        "weighted_vest",
        "weighted vest",
        "cable",
        "cables",
        "machine",
        "plate",
        "plates",
        "weight_plate",
        "weight plate",
        "smith_machine",
        "smith machine",
    }
)


def _normalise_phase(value: object) -> str:
    phase = str(value or "").strip().upper()
    return phase if phase in _CANONICAL_PHASES else ""


def _normalise_phase_list(value: object) -> set[str]:
    if isinstance(value, str):
        values = [value]
    elif isinstance(value, (list, tuple, set)):
        values = list(value)
    else:
        values = []
    return {
        phase
        for phase in (_normalise_phase(item) for item in values)
        if phase
    }


def _normalise_tokens(value: object) -> set[str]:
    """Normalise scalar/list metadata into comma-safe lower-case tokens."""
    if value is None:
        return set()

    values = list(value) if isinstance(value, (list, tuple, set)) else [value]
    raw: list[str] = []
    for item in values:
        text = str(item or "").strip()
        if not text:
            continue
        raw.extend(text.replace(",", " ").split())

    return {
        " ".join(token.strip().lower().replace("-", "_").split())
        for token in raw
        if token.strip()
    }


def _athlete_model(planning_brief: dict[str, Any]) -> dict[str, Any]:
    for key in ("athlete_model", "athlete_snapshot"):
        value = planning_brief.get(key)
        if isinstance(value, dict) and value:
            return value
    return {}


def _role_countdown_offset(role: dict[str, Any]) -> int | None:
    for key in (
        "countdown_offset",
        "scheduled_d_day",
        "scheduled_countdown_label",
        "countdown_label",
    ):
        value = role.get(key)
        if isinstance(value, int):
            return value if value >= 0 else None
        text = str(value or "").strip().upper()
        if text.startswith("D-"):
            try:
                return int(text[2:])
            except ValueError:
                continue
    return None


def _stage1_phase_for_offset(athlete_model: dict[str, Any], offset: int) -> str:
    """Independently resolve Stage 1 phase ownership for a D-day.

    Do not call the late-selector helper here. The release gate intentionally
    recomputes the mapping from the canonical Stage 1 ``phase_weeks.days`` data
    so a defect in selector phase resolution cannot automatically be repeated by
    the validator that is supposed to catch it.
    """
    phase_weeks = athlete_model.get("phase_weeks")
    if not isinstance(phase_weeks, dict):
        return ""
    phase_days = phase_weeks.get("days")
    if not isinstance(phase_days, dict):
        return ""

    normalised_days: dict[str, int] = {}
    for phase in _CANONICAL_PHASES:
        try:
            normalised_days[phase] = max(0, int(phase_days.get(phase, 0) or 0))
        except (TypeError, ValueError):
            return ""

    if not any(normalised_days.values()):
        return ""

    # Normal dated calendars include D-0 in their allocation; direct short
    # timelines and legacy phase-only records retain countdown-interval units.
    horizon = athlete_model.get("days_until_fight")
    inclusive = isinstance(horizon, (int, float)) and horizon > 13
    remaining = int(offset) + 1 if inclusive else max(1, int(offset))
    for phase in ("TAPER", "SPP", "GPP"):
        days = normalised_days[phase]
        if days <= 0:
            continue
        if remaining <= days:
            return phase
        remaining -= days
    return ""


def _scheduled_phase(
    role: dict[str, Any],
    *,
    athlete_model: dict[str, Any],
    week_phase: object,
) -> str:
    offset = _role_countdown_offset(role)
    if offset is not None:
        # Dated roles are fail-closed. Never fall back to a stale week/role phase
        # when Stage 1 phase authority is missing or cannot own this D-day.
        return _stage1_phase_for_offset(athlete_model, offset)
    return _normalise_phase(week_phase) or _normalise_phase(role.get("phase"))


def _is_clearly_loaded_strength_item(
    item: dict[str, Any],
    *,
    role: dict[str, Any],
    assignment: dict[str, Any],
) -> bool:
    slot_group = str(assignment.get("slot_group") or "").strip()
    category = str(role.get("category") or "").strip().lower()
    if slot_group != "strength_slots" and category != "strength":
        return False
    equipment = _normalise_tokens(item.get("equipment"))
    return bool(equipment & _LOADED_STRENGTH_EQUIPMENT)


def _phase_compatible_entries(
    entries: list[dict[str, Any]],
    *,
    phase: str,
) -> list[dict[str, Any]]:
    return [
        item
        for item in entries
        if phase in _normalise_phase_list(item.get("phases"))
    ]


def _iter_scheduled_roles(
    planning_brief: dict[str, Any],
) -> Iterable[tuple[str, dict[str, Any]]]:
    role_map = planning_brief.get("weekly_role_map")
    if not isinstance(role_map, dict):
        return
    for week in role_map.get("weeks", []) or []:
        if not isinstance(week, dict):
            continue
        week_phase = _normalise_phase(week.get("phase"))
        for role in week.get("session_roles", []) or []:
            if isinstance(role, dict):
                yield week_phase, role


def planner_authority_findings(planning_brief: dict[str, Any]) -> list[dict[str, Any]]:
    """Validate selected physical assignments against original bank authority."""
    if not isinstance(planning_brief, dict):
        return []

    athlete_model = _athlete_model(planning_brief)
    findings: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()

    for week_phase, role in _iter_scheduled_roles(planning_brief):
        assignments = role.get("selected_exercise_assignments")
        category = str(role.get("category") or "").strip().lower()
        if (
            role.get("late_fight_tail_owned")
            and category in {"strength", "conditioning"}
            and (not isinstance(assignments, list) or not assignments)
        ):
            explained = _is_safely_omittable_role(role)
            findings.append(
                {
                    "code": (
                        LATE_PHYSICAL_ROLE_SAFE_OMISSION_CODE
                        if explained
                        else "late_physical_role_missing_assignment"
                    ),
                    "severity": "info" if explained else "blocker",
                    "message": (
                        "An optional dated role exhausted its candidates: every one was rejected "
                        "by phase, window, sport or day-safety governance, so the day is empty."
                        if explained
                        else "A dated app-owned physical role has no deterministic exercise assignment."
                    ),
                    "countdown_label": str(
                        role.get("scheduled_countdown_label")
                        or role.get("countdown_label")
                        or ""
                    ).strip(),
                    "role_key": role.get("role_key"),
                    "scheduled_phase": _scheduled_phase(role, athlete_model=athlete_model, week_phase=week_phase),
                    "attempted_slot_groups": ["strength_slots", "conditioning_slots"],
                    "rejection_summary": role.get("late_assignment_diagnostics") or {},
                }
            )
            continue
        if not isinstance(assignments, list) or not assignments:
            continue

        offset = _role_countdown_offset(role)
        scheduled_phase = _scheduled_phase(
            role,
            athlete_model=athlete_model,
            week_phase=week_phase,
        )
        # The cap is the authority; a stored or hand-built envelope that forbids
        # loading is still honoured, so missing evidence never reads as allowed.
        envelope = role.get("effective_strength_envelope")
        loaded_allowed = loaded_work_permitted(role) and not (
            isinstance(envelope, dict) and envelope.get("loaded_allowed") is False
        )
        countdown_label = str(
            role.get("scheduled_countdown_label")
            or role.get("countdown_label")
            or (f"D-{offset}" if offset is not None else "")
        ).strip()

        for assignment in assignments:
            if not isinstance(assignment, dict):
                continue
            name = str(assignment.get("name") or "").strip()
            if not name:
                continue

            entries = original_bank_entries(assignment)
            if not entries:
                # Only original-bank-backed physical assignments are in scope,
                # except that a strength member with no load evidence on a day
                # that forbids loaded work is held: unknown load is not zero load.
                if not loaded_allowed and assignment.get("slot_group") == "strength_slots":
                    findings.append(
                        {
                            "code": "selected_loaded_exercise_forbidden",
                            "severity": "blocker",
                            "message": "A strength exercise with no bank load metadata was selected while the scheduled strength envelope forbids loaded work.",
                            "exercise": name,
                            "countdown_label": countdown_label,
                            "role_key": role.get("role_key"),
                        }
                    )
                continue

            identity = (
                countdown_label,
                str(role.get("role_key") or ""),
                name,
            )
            if identity in seen:
                continue
            seen.add(identity)

            if offset is not None and not scheduled_phase:
                findings.append(
                    {
                        "code": "selected_exercise_phase_unresolved",
                        "severity": "blocker",
                        "message": "A dated selected exercise could not be mapped to the canonical Stage 1 phase allocation.",
                        "exercise": name,
                        "countdown_label": countdown_label,
                        "role_key": role.get("role_key"),
                        "source_phase": assignment.get("source_phase"),
                    }
                )
                continue

            allowed_phases = sorted(
                {
                    phase
                    for item in entries
                    for phase in _normalise_phase_list(item.get("phases"))
                }
            )
            phase_entries = (
                _phase_compatible_entries(entries, phase=scheduled_phase)
                if scheduled_phase
                else entries
            )

            if scheduled_phase and allowed_phases and not phase_entries:
                findings.append(
                    {
                        "code": "selected_exercise_phase_ineligible",
                        "severity": "blocker",
                        "message": "Selected exercise is not permitted by its original bank metadata for the scheduled Stage 1 phase.",
                        "exercise": name,
                        "scheduled_phase": scheduled_phase,
                        "allowed_phases": allowed_phases,
                        "countdown_label": countdown_label,
                        "role_key": role.get("role_key"),
                        "source_phase": assignment.get("source_phase"),
                    }
                )
                continue

            if (
                # Countdown proximity does not transfer exercise authority from
                # the normal camp planner to the dedicated late-tail selector.
                role.get("late_fight_tail_owned")
                and offset is not None
                and phase_entries
                and not late_window_allowed(phase_entries, offset=offset)
            ):
                findings.append(
                    {
                        "code": "selected_exercise_late_window_ineligible",
                        "severity": "blocker",
                        "message": "Selected exercise is outside every explicit late-window permission declared by its original bank metadata.",
                        "exercise": name,
                        "scheduled_phase": scheduled_phase,
                        "countdown_label": countdown_label,
                        "role_key": role.get("role_key"),
                    }
                )

            if not loaded_allowed and any(
                _is_clearly_loaded_strength_item(
                    item,
                    role=role,
                    assignment=assignment,
                )
                for item in phase_entries
            ):
                findings.append(
                    {
                        "code": "selected_loaded_exercise_forbidden",
                        "severity": "blocker",
                        "message": "A clearly loaded strength exercise was selected while the scheduled strength envelope forbids loaded work.",
                        "exercise": name,
                        "scheduled_phase": scheduled_phase,
                        "countdown_label": countdown_label,
                        "role_key": role.get("role_key"),
                    }
                )

    return findings


def late_physical_planner_preflight(planning_brief: dict[str, Any]) -> list[dict[str, Any]]:
    """Fail before model rendering for canonically late-tail-owned physical roles only."""
    from .goal_preservation import _effective_map

    weeks = []
    for week in _effective_map(planning_brief).get("weeks", []) or []:
        roles = []
        for role in week.get("session_roles", []) or []:
            if (
                not role.get("late_fight_tail_owned")
                or role.get("category") not in {"strength", "conditioning"}
                or role.get("nonphysical")
                or role.get("preferred_pool") == "rehab_slots_or_recovery_only"
                or role.get("role_key") in {"hard_sparring_day", "light_combat_day"}
            ):
                continue
            assignments = role.get("selected_exercise_assignments")
            valid_members = [
                item
                for item in assignments or []
                if isinstance(item, dict)
                and item.get("name")
                and original_bank_entries(item)
            ] if isinstance(assignments, list) else []
            roles.append({**role, "selected_exercise_assignments": valid_members})
        weeks.append({**week, "session_roles": roles})
    return planner_authority_findings({**planning_brief, "weekly_role_map": {"weeks": weeks}})


def _authority_findings_from_report(
    report: dict[str, Any],
    *,
    codes: frozenset[str] = PLANNER_AUTHORITY_BLOCKER_CODES,
) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    for field in ("errors", "blocking_warnings", "warnings", "review_flags"):
        # A malformed collection (anything but a list) must not crash the gate.
        # The release policy already records it via release_policy_malformed_fields.
        collection = report.get(field)
        if not isinstance(collection, list):
            continue
        for item in collection:
            if not isinstance(item, dict):
                continue
            code = str(item.get("code") or "").strip()
            if code not in codes:
                continue
            identity = (
                code,
                str(item.get("exercise") or ""),
                str(item.get("countdown_label") or ""),
            )
            if identity in seen:
                continue
            seen.add(identity)
            findings.append(dict(item))
    return findings


# An independent planner-authority gate before athlete release.
# ``fightcamp.stage2_pipeline`` and ``fightcamp.stage2_policy`` apply these
# wrappers where they define the functions, so every importer gets the governed
# version.


def governed_validator_report_builder(original_report_builder):
    """Validator reports carry planner-authority findings as errors."""

    @wraps(original_report_builder)
    def authority_report_builder(*, planning_brief: dict, final_plan_text: str, final_programme: bool = True):
        report = original_report_builder(
            planning_brief=planning_brief,
            final_plan_text=final_plan_text,
            **({"final_programme": False} if not final_programme else {}),
        )
        findings = planner_authority_findings(planning_brief)
        if not findings:
            return report

        errors = [
            dict(item)
            for item in report.get("errors", []) or []
            if isinstance(item, dict)
        ]
        existing = {
            (
                str(item.get("code") or ""),
                str(item.get("exercise") or ""),
                str(item.get("countdown_label") or ""),
            )
            for item in errors
        }
        for finding in findings:
            identity = (
                str(finding.get("code") or ""),
                str(finding.get("exercise") or ""),
                str(finding.get("countdown_label") or ""),
            )
            if identity not in existing:
                errors.append(finding)
                existing.add(identity)

        return {
            **report,
            "errors": errors,
            "is_valid": False,
            "planner_authority_integrity_findings": findings,
            "planner_authority_integrity_finding_count": len(findings),
        }

    return authority_report_builder


def governed_release_policy(original_release_policy):
    """Authority blockers hold release; missing exposures are flagged for admin review."""

    @wraps(original_release_policy)
    def authority_release_policy(validator_report: dict):
        # Capture integrity blockers before the ordinary policy transforms the
        # report, then also inspect its result. This gate must not depend on the
        # observational policy preserving a particular field layout.
        blockers = _authority_findings_from_report(
            validator_report, codes=AUTHORITY_RELEASE_HOLD_CODES
        )
        report = original_release_policy(validator_report)
        if not blockers:
            blockers = _authority_findings_from_report(
                report, codes=AUTHORITY_RELEASE_HOLD_CODES
            )

        # Missing exposures are surfaced for admin review, never held.
        missing = _authority_findings_from_report(
            validator_report, codes=_AUTHORITY_ADMIN_FLAG_CODES
        ) or _authority_findings_from_report(report, codes=_AUTHORITY_ADMIN_FLAG_CODES)
        if missing:
            admin_flags = [
                *(report.get("admin_review_blocking_flags") or []),
                *missing,
            ]
            report = {
                **report,
                "admin_review_blocking_flags": admin_flags,
                "admin_review_blocking_flag_count": len(admin_flags),
                "planner_authority_missing_exposure_findings": missing,
                "planner_authority_missing_exposure_count": len(missing),
            }
            if not blockers and report.get("release_decision") == "publish":
                report = {**report, "release_decision": "publish_with_flags"}

        if not blockers:
            return report

        return {
            **report,
            "planner_authority_integrity_findings": blockers,
            "planner_authority_integrity_finding_count": len(blockers),
            "planner_authority_integrity_hold": True,
            "release_decision": "hold",
            "is_athlete_releasable": False,
            "is_publishable": False,
        }

    return authority_release_policy


def governed_build_stage2_retry(original_build_retry):
    """A retry cannot repair an authority violation: it requires planner regeneration."""

    @wraps(original_build_retry)
    def authority_build_stage2_retry(*args, **kwargs):
        result = original_build_retry(*args, **kwargs)
        report = result.get("validator_report") if isinstance(result, dict) else None
        blockers = (
            _authority_findings_from_report(report)
            if isinstance(report, dict)
            else []
        )
        if not blockers:
            return result

        # Renderer/LLM repair cannot make an upstream illegal candidate legal.
        # Keep the plan held and require deterministic planner regeneration.
        return {
            **result,
            "needs_retry": False,
            "requires_planner_regeneration": True,
            "repair_prompt": None,
            "summary": "FAIL: selected exercise authority requires deterministic planner regeneration.",
            "summary_lines": [
                str(item.get("message") or "Planner authority violation.")
                for item in blockers
            ],
        }

    return authority_build_stage2_retry
