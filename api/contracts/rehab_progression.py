"""The one authoritative rehab stage progression path for policy-backed episodes.

1. Baseline: the report ladder (``rehab_stage``) supplies CALM or RESTORE. A
   negative exposure response holds the episode at CALM until a later explicit
   injury-specific improvement.
2. Higher stages: each composed family + profile transition is evaluated against
   this episode's own exposure history. A stage advances only when the
   transition is open, declares at least one source-backed clinical criterion,
   every requirement passes and the target stage is live in the policy.

Reported rehabilitation permission is an explicit ceiling for reviewed LOAD
options. Training scope, camp phase, elapsed time and
whole-athlete signals cannot supply that permission or injury tolerance.
Missing evidence or a missing captured input is reported, never assumed.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import re

from fightcamp.injury_negation import remove_negated_phrases
from typing import Any, Mapping, Sequence

from fightcamp.rehab_clinical import ClinicalPolicy, content_hash
from fightcamp.rehab_pathways import PathwayTransition, TransitionRequirement

from .rehab_evidence import (
    FAIL_DURING_RESPONSE_WORSE, FAIL_NEXT_DAY_RESPONSE_WORSE, group_events, has_defined_prescribed_dose,
    has_measured_amount, has_tolerated_response, performed_reviewed_work, read_exact_events, side_matches,
)

#: Functional checkpoints whose input the app actually captures. Data cannot
#: claim capture; a checkpoint becomes evaluable only when code reads its input.
from .rehab_assessment import AssessmentContext, input_definitions, read_assessment_input
from .achilles_restore_load import CRITERION_ID, review_achilles_restore_load
from .clinical_review_validity import ClinicalReviewInput, ReviewReason, evaluate_clinical_review
from .clinical_progression_review import CLINICAL_REVIEW_REGISTRY
from .clinician_clearance import LOAD_PERMISSION_CHECKPOINT, achilles_load_permission_reason, permits_rehabilitation_loading
from .lateral_elbow_progression import CRITERION as ELBOW_CRITERION, PERMISSION_CRITERION, evaluate_elbow_entry, evaluate_elbow_permission
from .ankle_restore_load import CRITERION as ANKLE_CRITERION, evaluate_ankle_permission

from .shoulder_restore_load import CRITERION as SHOULDER_CRITERION, evaluate_shoulder_permission

CAPTURED_FUNCTIONAL_CHECKPOINTS: frozenset[str] = frozenset(
    [*(key[0] for key in CLINICAL_REVIEW_REGISTRY._definitions), LOAD_PERMISSION_CHECKPOINT, ELBOW_CRITERION, PERMISSION_CRITERION, ANKLE_CRITERION, SHOULDER_CRITERION])

PASS, FAIL, UNKNOWN, MISSING_INPUT = "pass", "fail", "unknown", "missing_input"
NOT_APPLICABLE = "not_applicable"


def _instant(value):
    try:
        result = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return result if result.tzinfo else result.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def episode_setback_at(injury: Mapping[str, Any], exposures: Sequence[Mapping[str, Any]]):
    negatives = []
    for row in exposures:
        raw = row.get("event_json") or row
        if str(row.get("athlete_id")) != str(injury.get("athlete_id")):
            continue
        if str(raw.get("injury_id")) != str(injury.get("id")) or str(raw.get("injury_episode_id")) != str(injury.get("episode_id")):
            continue
        # Retain conservative handling of partial historical adverse records,
        # but a known different side/region cannot hold this episode's tissue.
        if raw.get("body_region") and injury.get("body_region") and raw["body_region"] != injury["body_region"]:
            continue
        if raw.get("side") and not side_matches(str(injury.get("side") or "unknown"), raw["side"]):
            continue
        response, dose = raw.get("response") or {}, raw.get("dose_completed") or {}
        stamps = []
        if (response.get("during_response") == "worse" or response.get("next_day_response") == "worse"
                or response.get("stopped_due_to_symptoms") or response.get("worsening_reported") or dose.get("stopped_early")):
            if (response.get("during_response") == "worse" or response.get("stopped_due_to_symptoms")
                    or response.get("worsening_reported") or dose.get("stopped_early")):
                stamps.append(row.get("during_response_recorded_at") or row.get("created_at") or raw.get("occurred_at"))
            if response.get("next_day_response") == "worse":
                stamps.append(row.get("response_recorded_at") or row.get("created_at") or raw.get("occurred_at"))
            for value in stamps:
                stamp = _instant(value)
                if stamp is None:
                    return datetime.max.replace(tzinfo=timezone.utc)
                negatives.append(stamp)
    return max(negatives, default=None)


def _improvement_at(injury):
    return (_instant(injury.get("rehab_improvement_at"))
            or (_instant(injury.get("latest_reported_at")) if injury.get("latest_reported_status") == "improving" else None))


def _latest_setback_at(injury, exposures):
    # Exact episode injury reports count even on days without a rehab exposure.
    return max(filter(None, [episode_setback_at(injury, exposures),
                             _instant(injury.get("assessment_setback_at"))]), default=None)


def _permission_entry(transition, policy):
    # Publication already supplies the stage and prescription. There is no
    # additional per-profile opt-in flag or pilot registry.
    return (transition.promotable and transition.to_stage in policy.live_stages
            and any(p.stage == transition.to_stage and p.range_choice and p.resistance
                    for p in policy.prescriptions))


def _resolved_setback(policy, transition, injury, exposures, latest, performed, as_of):
    """Bounded re-entry after a flare, using existing observations only.

    See docs/rehab-progression-investigation.md for source scope and chronology.
    This never clears clinical restrictions or supplies permission. Other
    profiles/transitions retain their unresolved-negative hold.
    """
    if (not _permission_entry(transition, policy)
            or not latest or not latest.response_consistent or latest.negative_reasons):
        return False
    setback = _latest_setback_at(injury, exposures)
    improvements = [(stamp, report["id"]) for report in injury.get("rehab_improvement_reports", ())
                    if (stamp := _instant(report.get("reported_at"))) and setback and setback < stamp <= as_of]
    if not improvements:
        return False
    improvement, report_id = min(improvements)
    if not setback or not improvement or not setback < improvement <= as_of:
        return False
    for event in latest.events:
        # Current completion evidence records the frozen completed_at here.
        # created_at only dates ingestion: a retry/backfill cannot make older
        # work new. Legacy midnight markers remain conservative within a day.
        performed_at = _instant(event.provenance.recorded_at)
        if (event not in performed or not performed_at or not improvement < performed_at <= as_of
                or event.response.during_response not in {"better", "same"}
                or event.response.next_day_response not in {"better", "same"}):
            return False
    return {"recovery_report_id": report_id, "recovery_reported_at": improvement.isoformat(),
            "resolved_setback_at": setback.isoformat()}


def _result(requirement: TransitionRequirement, status: str, reason: str, events=()) -> dict[str, Any]:
    return {"requirement_id": requirement.requirement_id, "kind": requirement.kind, "basis": requirement.basis,
            "status": status, "reason_code": reason, "evidence_ids": [str(e.exposure_id) for e in events]}


def tolerated_prerequisite_ids(injury, policy, exposures, *, history_truncated=False, as_of=None):
    if history_truncated:
        return set()
    as_of = as_of or datetime.now(timezone.utc)
    events, _ = read_exact_events(athlete_id=str(injury.get("athlete_id") or ""), injury=injury,
                                  exposure_rows=exposures)
    setback = episode_setback_at(injury, exposures)
    reviewed = {p.drill_id: p for p in policy.prescriptions}
    return {
        event.drill_id
        for group in group_events(events) if has_tolerated_response(group)
        for event in performed_reviewed_work(group.events, policy.policy_id, reviewed)
        if (recorded_at := _instant(event.provenance.recorded_at))
        and event.occurred_at <= as_of and recorded_at <= as_of
        and (setback is None or min(event.occurred_at, recorded_at) > setback)
    }


def exercise_clearance_token(policy, prescription):
    return content_hash([policy.content_hash, prescription.drill_id, prescription.bank_hash])


def has_exercise_clearance(injury, policy, prescription):
    if not permits_rehabilitation_loading(injury):
        return False
    permission = injury["clinician_clearance"]["rehabilitation_permission"]
    return permission.get("approved_load_option") == exercise_clearance_token(policy, prescription)


def clinical_review_matches_episode(context, injury, policy, transition, exposures, *, history_truncated, as_of):
    assessed = AssessmentContext.from_injury(injury, as_of=as_of,
        setback_at=episode_setback_at(injury, exposures), history_truncated=history_truncated)
    return (
        (context.athlete_id, context.injury_id, context.injury_episode_id, context.side,
         context.profile_id, context.policy_version, context.policy_hash,
         context.transition.from_stage, context.transition.to_stage) ==
        (str(injury.get("athlete_id")), str(injury.get("id")), str(injury.get("episode_id")), injury.get("side"),
         policy.policy_id, policy.version, policy.content_hash, transition.from_stage, transition.to_stage)
        and not assessed.medical_hold
        and assessed.history_complete
        and injury.get("latest_reported_status") != "worse"
        and injury.get("status") in {"open", "monitoring"}
        and (not assessed.setback_at or context.current_packet.evidence_cutoff > assessed.setback_at)
    )


def evaluate_transition(transition: PathwayTransition, *, policy: ClinicalPolicy, injury: Mapping[str, Any],
                        exposures: Sequence[Mapping[str, Any]], history_truncated: bool = False,
                        as_of: datetime | None = None,
                        clinical_review_input: ClinicalReviewInput | None = None) -> dict[str, Any]:
    """Evaluate one declared transition. Pure; never changes a stage itself."""
    if clinical_review_input is not None and as_of is None:
        raise ValueError("shared clinical review integration requires explicit as_of")
    as_of = as_of or datetime.now(timezone.utc)
    events, ignored = read_exact_events(athlete_id=str(injury.get("athlete_id") or ""), injury=injury,
                                        exposure_rows=exposures)
    groups = group_events(events)
    reviewed = {p.drill_id: p for p in policy.prescriptions if p.stage == transition.from_stage}
    # Exposure to this policy's reviewed work for the stage being left, against
    # the same reviewed bank content, with a stated demand. Unknown demand is a
    # valid observation but never progression evidence.
    performed = performed_reviewed_work(events, policy.policy_id, reviewed)
    performed_groups = [g for g in groups if g.group_id and any(e in performed for e in g.events)]
    latest = performed_groups[-1] if performed_groups else None
    # Later work still needs its own response. Removing the permission shortcut
    # must not let an older RESTORE answer stand in for a pending LOAD answer.
    response_latest = groups[-1] if groups and _permission_entry(transition, policy) else latest
    event_ids = {str(e.exposure_id) for e in events}
    unreadable_owned_work = False
    if _permission_entry(transition, policy):
        for row in exposures:
            raw = row.get("event_json") or row
            if (str(row.get("athlete_id")) == str(injury.get("athlete_id"))
                    and str(raw.get("injury_id")) == str(injury.get("id"))
                    and str(raw.get("injury_episode_id")) == str(injury.get("episode_id"))
                    and (not raw.get("side") or side_matches(str(injury.get("side")), raw["side"]))
                    and (not raw.get("body_region") or not injury.get("body_region") or raw["body_region"] == injury["body_region"])
                    and str(raw.get("exposure_id")) not in event_ids):
                unreadable_owned_work = True
    results = []
    for requirement in transition.requirements:
        kind = requirement.kind
        if kind == "no_unresolved_setback":
            if injury.get("latest_reported_status") == "worse":
                results.append(_result(requirement, FAIL, "current_report_worse"))
            elif groups and groups[-1].negative_reasons:
                results.append(_result(requirement, FAIL, groups[-1].negative_reasons[0], groups[-1].events))
            elif any(g.negative_reasons for g in groups) or _latest_setback_at(injury, exposures):
                resolution = _resolved_setback(policy, transition, injury, exposures, latest, performed, as_of)
                if resolution:
                    results.append({**_result(requirement, PASS, "setback_resolved_by_improvement_and_reviewed_response", latest.events),
                                    **resolution})
                else:
                    reason = ("unresolved_historical_negative_response" if any(g.negative_reasons for g in groups)
                              else "unresolved_injury_checkin_setback")
                    results.append(_result(requirement, UNKNOWN, reason,
                                           [e for g in groups if g.negative_reasons for e in g.events]))
            else:
                results.append(_result(requirement, PASS, "no_negative_response"))
        elif kind == "complete_history":
            results.append(_result(requirement, UNKNOWN, "history_truncated") if history_truncated
                           else _result(requirement, PASS, "history_complete"))
        elif kind == "completed_reviewed_exposure":
            qualifying = [e for e in performed if e.dose_completed.completion_state == "quantified"
                          or not requirement.requires_defined_dose or has_defined_prescribed_dose(e)]
            if qualifying:
                results.append(_result(requirement, PASS, "reviewed_stage_work_performed", qualifying))
            elif performed:
                # "Done as shown" of self-paced work is not completion of a defined dose.
                results.append(_result(requirement, UNKNOWN, "no_defined_dose_completed", performed))
            else:
                results.append(_result(requirement, UNKNOWN, "no_reviewed_stage_exposure"))
        elif kind == "measured_dose":
            measured = [e for e in performed if has_measured_amount(e)]
            results.append(_result(requirement, PASS, "measured_dose_completed", measured) if measured
                           else _result(requirement, UNKNOWN, "no_measured_dose"))
        elif kind in {"during_session_response", "next_day_response"}:
            field = "during_response" if kind == "during_session_response" else "next_day_response"
            response_group = response_latest
            if unreadable_owned_work:
                results.append(_result(requirement, UNKNOWN, "incomplete_prior_rehab_evidence"))
            elif response_group is None:
                results.append(_result(requirement, UNKNOWN, "no_reviewed_response_group"))
            elif not response_group.group_id or not response_group.response_consistent:
                results.append(_result(requirement, UNKNOWN, "inconsistent_response_group", response_group.events))
            else:
                answer = getattr(response_group.events[0].response, field)
                if answer in requirement.allowed_responses:
                    results.append(_result(requirement, PASS, f"{field}_{answer}", response_group.events))
                elif answer == "worse":
                    reason = FAIL_DURING_RESPONSE_WORSE if field == "during_response" else FAIL_NEXT_DAY_RESPONSE_WORSE
                    results.append(_result(requirement, FAIL, reason, response_group.events))
                else:
                    results.append(_result(requirement, UNKNOWN, f"{field}_{answer}", response_group.events))
        elif kind == "minimum_observations":
            count = len(performed_groups)
            results.append(_result(requirement, PASS if count >= requirement.minimum else UNKNOWN,
                                   f"observed_response_groups_{count}_of_{requirement.minimum}",
                                   [e for g in performed_groups for e in g.events if e in performed]))
        elif kind == "functional_checkpoint":
            if (requirement.checkpoint == SHOULDER_CRITERION and policy.policy_id == "shoulder_tendonitis"
                    and (transition.from_stage, transition.to_stage) == ("restore", "load")):
                context = AssessmentContext.from_injury(injury, as_of=as_of,
                    setback_at=episode_setback_at(injury, exposures), history_truncated=history_truncated)
                entry = evaluate_shoulder_permission(context)
                results.append(_result(requirement, entry["status"], entry["reason_code"]))
            elif (requirement.checkpoint == ANKLE_CRITERION and policy.policy_id == "ankle_sprain"
                    and (transition.from_stage, transition.to_stage) == ("restore", "load")):
                context = AssessmentContext.from_injury(injury, as_of=as_of,
                    setback_at=episode_setback_at(injury, exposures), history_truncated=history_truncated)
                entry = evaluate_ankle_permission(context)
                results.append(_result(requirement, entry["status"], entry["reason_code"]))
            elif (requirement.checkpoint == PERMISSION_CRITERION and policy.policy_id == "elbow_tendonitis"
                    and (transition.from_stage, transition.to_stage) == ("restore", "load")):
                context = AssessmentContext.from_injury(injury, as_of=as_of,
                    setback_at=episode_setback_at(injury, exposures), history_truncated=history_truncated)
                entry = evaluate_elbow_permission(context)
                results.append(_result(requirement, entry["status"], entry["reason_code"]))
            elif (requirement.checkpoint == ELBOW_CRITERION and policy.policy_id == "elbow_tendonitis"
                    and (transition.from_stage, transition.to_stage) == ("restore", "load")):
                context = AssessmentContext.from_injury(injury, as_of=as_of,
                    setback_at=episode_setback_at(injury, exposures), history_truncated=history_truncated)
                entry = evaluate_elbow_entry(context)
                results.append({**_result(requirement, entry["status"], entry["reason_code"]),
                                "assessment_observation_id": entry.get("observation_id")})
            elif (policy.policy_id in {"wrist_sprain", "fingers_sprain"}
                    and requirement.checkpoint == f"{policy.policy_id}_reported_load_permission_v1"
                    and transition.to_stage == "load"):
                episode_start = _instant(injury.get("assessment_episode_started_at"))
                if not permits_rehabilitation_loading(injury):
                    results.append(_result(requirement, UNKNOWN, "rehabilitation_loading_not_reported"))
                elif episode_start is None:
                    results.append(_result(requirement, UNKNOWN, "injury_onset_unknown"))
                elif as_of - episode_start < timedelta(days=28):
                    results.append(_result(requirement, FAIL, f"{policy.policy_id}_loading_too_early"))
                else:
                    results.append(_result(requirement, PASS, "reported_permission_and_option_applicable"))
            elif (policy.policy_id == "knee_pain"
                    and requirement.checkpoint == "knee_pain_reported_load_permission_v1"
                    and transition.to_stage == "load"):
                description = remove_negated_phrases(str(injury.get("description") or "")).lower()
                if re.search(r"\b(lock\w*|giv(?:es|ing) way|gave way|instabil\w*|unstable|fracture|cannot bear weight|unable to bear weight)\b",
                             description):
                    results.append(_result(requirement, FAIL, "knee_loading_concerning_symptoms"))
                elif permits_rehabilitation_loading(injury):
                    results.append(_result(requirement, PASS, "reported_permission_and_option_applicable"))
                else:
                    results.append(_result(requirement, UNKNOWN, "rehabilitation_loading_not_reported"))
            elif requirement.checkpoint == "reported_exercise_load_clearance_v1" and transition.to_stage == "load":
                allowed = any(p.stage == "load" and p.requires_exercise_clearance
                              and has_exercise_clearance(injury, policy, p) for p in policy.prescriptions)
                results.append(_result(requirement, PASS if allowed else UNKNOWN,
                                       "exercise_load_clearance_reported" if allowed else "exercise_load_clearance_missing"))
            elif ((policy.injury_type in {"strain", "contusion", "impingement", "tendonitis"} or policy.pathway_family == "nonspecific_msk_symptoms"
                   or policy.policy_id in {"shoulder_sprain", "toe_sprain", "hand_sprain"})
                    and requirement.checkpoint == f"{policy.policy_id}_reported_load_permission_v1"
                    and transition.to_stage == "load"):
                allowed = permits_rehabilitation_loading(injury)
                results.append(_result(requirement, PASS if allowed else UNKNOWN,
                                       "reported_permission_and_option_applicable" if allowed
                                       else "rehabilitation_loading_not_reported"))
            elif (requirement.checkpoint == LOAD_PERMISSION_CHECKPOINT and policy.policy_id == "achilles_tendonitis"
                    and (transition.from_stage, transition.to_stage) == ("restore", "load")):
                reason = achilles_load_permission_reason(injury)
                results.append(_result(requirement, UNKNOWN if reason else PASS,
                                       reason or "reported_permission_and_option_applicable"))
            elif (requirement.checkpoint == CRITERION_ID and policy.policy_id == "achilles_tendonitis"
                    and (transition.from_stage, transition.to_stage) == ("restore", "load")):
                context = AssessmentContext.from_injury(injury, as_of=as_of,
                    setback_at=episode_setback_at(injury, exposures), history_truncated=history_truncated)
                review = review_achilles_restore_load(context)
                results.append({**_result(requirement, review["status"], review["reason_codes"][0]),
                                "clinical_review": review})
            elif clinical_review_input is not None and requirement.checkpoint == clinical_review_input.context.criterion_id:
                supplied = clinical_review_input
                context = supplied.context
                if not clinical_review_matches_episode(context, injury, policy, transition, exposures,
                                                       history_truncated=history_truncated, as_of=as_of):
                    results.append(_result(requirement, UNKNOWN, ReviewReason.ENGINE_CONTEXT.value))
                else:
                    review = evaluate_clinical_review(context, supplied.reviews, as_of=as_of,
                        lifecycle=supplied.lifecycle, registry=supplied.registry, trust=supplied.trust)
                    result = review.model_dump(mode="json")
                    results.append({**_result(requirement, review.criterion_status.value, result["reason_codes"][0]),
                                    "clinical_review": result})
            elif CLINICAL_REVIEW_REGISTRY.current(requirement.checkpoint) is not None:
                results.append(_result(requirement, UNKNOWN, ReviewReason.MISSING.value))
            else:
                # Availability declarations cannot satisfy clinical checkpoints.
                results.append(_result(requirement, MISSING_INPUT, f"functional_checkpoint_not_captured:{requirement.checkpoint}"))
        elif kind == "input_availability":
            if requirement.checkpoint not in input_definitions():
                results.append(_result(requirement, MISSING_INPUT, f"assessment_input_not_captured:{requirement.checkpoint}"))
            else:
                context = AssessmentContext.from_injury(injury, as_of=as_of,
                    setback_at=episode_setback_at(injury, exposures), history_truncated=history_truncated)
                observed = read_assessment_input(requirement.checkpoint, context)
                results.append({**_result(requirement, observed["status"], observed["reason_code"]),
                                "checkpoint_observation": observed})
    reasons = [r["reason_code"] for r in results if r["status"] not in {PASS, NOT_APPLICABLE}]
    if transition.closed_reason:
        status, reasons = "closed", ["transition_closed_by_profile", *reasons]
    elif reasons:
        status = "blocked"
    elif not transition.promotable:
        status, reasons = "blocked", ["no_clinical_criteria_declared"]
    else:
        status = "met"
    live = transition.to_stage in policy.live_stages
    if status == "met" and not live:
        reasons = ["target_stage_not_activated"]
    return {"from_stage": transition.from_stage, "to_stage": transition.to_stage, "status": status,
            "reason_codes": reasons, "target_stage_live": live, "closed_reason": transition.closed_reason,
            "missing_inputs": [r["reason_code"].split(":", 1)[1] for r in results if r["status"] == MISSING_INPUT],
            "requirements": results, "ignored_evidence": dict(sorted(ignored.items()))}


def resolve_reviewed_progression(injury: Mapping[str, Any], *, base_stage: str,
                                policy: ClinicalPolicy, exposures: Sequence[Mapping[str, Any]],
                                history_truncated: bool = False, as_of: datetime | None = None,
                                clinical_review_inputs: Mapping[str, ClinicalReviewInput] | None = None,
                                target_content_available: Mapping[str, bool] | None = None) -> dict[str, Any]:
    # Baseline: unchanged from the CALM/RESTORE-only engine.
    stage = base_stage if base_stage in {"calm", "restore"} else "calm"
    reasons = ["baseline_only_v1"]
    setback = _latest_setback_at(injury, exposures)
    reported_at = _improvement_at(injury)
    improving_after = reported_at and setback and reported_at > setback
    if injury.get("latest_reported_status") == "worse" or (setback and not improving_after):
        stage, reasons = "calm", ["episode_setback_loading_held"]
    if history_truncated:
        reasons.append("older_history_truncated_no_advanced_progression")
    result: dict[str, Any] = {"stage": stage, "reason_codes": reasons, "evidence_ids": [], "engine_version": "2"}
    # Declared transitions: one rung at a time, each judged on its own stage's work.
    by_source = {t.from_stage: t for t in policy.transitions}
    while stage in by_source:
        transition = by_source[stage]
        evaluation = evaluate_transition(transition, policy=policy, injury=injury,
            exposures=exposures, history_truncated=history_truncated, as_of=as_of,
            clinical_review_input=next((clinical_review_inputs[r.checkpoint] for r in transition.requirements
                if r.checkpoint in (clinical_review_inputs or {})), None))
        if (evaluation["status"] == "met" and target_content_available is not None
                and not target_content_available.get(evaluation["to_stage"], False)):
            evaluation.update(status="blocked", reason_codes=["reviewed_target_content_unavailable"])
        if evaluation["status"] != "met" or not evaluation["target_stage_live"]:
            result["next_transition"] = evaluation
            break
        stage = evaluation["to_stage"]
        result.update(stage=stage, reason_codes=[f"transition_met:{evaluation['from_stage']}->{stage}"])
        result["evidence_ids"] = list(dict.fromkeys(
            [*result["evidence_ids"], *(i for r in evaluation["requirements"] for i in r["evidence_ids"])]))
    return result
