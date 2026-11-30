"use client";

import { useState } from "react";
import type { InjuryFlagRecord } from "@/lib/types";
import { InjuryChevron, InjuryDetailSheet } from "./injury-detail-sheet";

const STAGES = ["calm", "restore", "load", "dynamic", "return"] as const;
const LABELS: Record<string, string> = { calm: "Calm", restore: "Restore", load: "Load", dynamic: "Dynamic", return: "Return" };
const STAGE_MEANINGS: Record<string, string> = {
  calm: "Protecting the area.", restore: "Comfortable movement.", load: "Strengthening.",
  dynamic: "Faster, controlled movement.", return: "Sport-specific rehab.",
};
const REQUIREMENTS: Record<string, string> = {
  no_unresolved_setback: "Injury response", complete_history: "Rehab records available",
  completed_reviewed_exposure: "Complete this stage’s rehab", during_session_response: "How you felt after rehab",
  next_day_response: "Next-day check-in", functional_checkpoint: "Clearance and safety checks",
};
const REASONS: Record<string, string> = {
  episode_setback_loading_held: "Your injury got worse. Follow today’s guidance and your clinician’s limits.",
  ankle_sprain_or_side_not_reported: "Add which ankle is injured to see if you can start loading.",
  ankle_conflicting_or_unsupported_presentation: "Your ankle symptoms are holding loading for now.",
  ankle_loading_severity_not_supported: "This starter is for a mild sprain. Follow today’s rehab.",
  assessment_observation_missing: "LOAD is on hold. Your elbow records do not confirm grip, movement or exercise tolerance. Follow today’s guidance.",
  elbow_function_assessment_incomplete: "LOAD is on hold. Your elbow records do not confirm grip, movement or exercise tolerance. Follow today’s guidance.",
  elbow_lateral_applicability_not_confirmed: "This exercise is for pain on the outside of the elbow. Add the location in Edit injury.",
  elbow_function_or_safety_not_acceptable: "Your reported elbow function or symptoms do not support this starter yet.",
  elbow_later_unsatisfactory_function: "A later assessment reported unsuitable elbow function. An older assessment cannot replace it.",
  elbow_hand_weight_option_not_recommended: "Your clinician has not recommended this exact starter.",
  elbow_conflicting_or_unsupported_presentation: "Your injury details include a different elbow presentation or another concern.",
  elbow_loading_severity_not_supported: "Your current injury severity does not support this starter. Follow today's conservative guidance.",
  assessment_observation_stale_or_future: "Suitability evidence isn't current for this injury. Loading on hold; follow today's guidance.",
  assessment_history_incomplete: "Assessment history is unavailable. Loading stays on hold.",
  assessment_medical_or_setback_hold: "A worsening response or medical concern is holding progression.",
  rehabilitation_loading_not_reported: "Add your rehab loading permission in Clearance & restrictions.",
  achilles_midportion_not_confirmed: "This exercise is for pain above the heel. Add the location in Edit injury.",
  injury_loading_safety_hold: "Your current injury restrictions take priority over loading permission.",
  current_report_worse: "Your injury got worse. Follow today’s guidance.",
  unresolved_historical_negative_response: "A previous worsening response is still holding progression.",
  unresolved_injury_checkin_setback: "You reported this injury worse earlier. Log today’s rehab and how it felt to move on.",
  incomplete_prior_rehab_evidence: "Your past rehab record is incomplete. Loading stays on hold.",
  prior_stage_work_not_required_for_reported_permission: "Prior rehab logs are not required for this clinician-permitted entry.",
  prior_restore_not_required_for_reported_permission: "Prior RESTORE logs are not required for this clinician-permitted entry.",
  no_prior_rehab_response_to_resolve: "No past rehab response is recorded. This does not prove tolerance.",
  history_truncated: "Your full rehab history is unavailable. Progression stays on hold.",
  reviewed_target_content_unavailable: "No approved next-stage exercise matches your current injury and equipment.",
  target_equipment_unavailable: "This needs equipment you haven’t listed. Add it if you have it; otherwise follow today’s rehab.",
  target_adverse_response_unresolved: "This loading exercise is held after a worse response. Follow today’s rehab and clinician advice.",
  target_stage_not_activated: "The next stage is not available in Unlxck yet.",
  no_clinical_criteria_declared: "This progression has not been activated in Unlxck.",
  transition_closed_by_profile: "This stage is not available for this injury profile.",
  no_reviewed_stage_exposure: "Complete your current rehabilitation exercise in Today.",
  no_defined_dose_completed: "No completed current-stage prescription is recorded yet.",
  no_reviewed_response_group: "An injury response after current-stage rehab is still needed.",
  during_response_not_reported: "Record how rehab felt on Today. Your latest answer that day counts.",
  next_day_response_not_reported: "Answer the next-day rehab follow-up when it appears in Today.",
  next_day_response_not_yet_known: "Tomorrow, answer the follow-up on Today about this rehab.",
  next_day_response_not_sure: "Your next-day response is unclear. Loading stays on hold. Follow today’s rehab.",
  during_response_not_sure: "Your rehab response is unclear. Follow today’s permitted rehab.",
  inconsistent_response_group: "Your last rehab responses are missing or do not match. Loading stays on hold.",
  fail_stopped_due_to_symptoms: "Stopped rehab or worsening symptoms are still holding loading. Follow your current injury guidance.",
  fail_during_response_worse: "Your injury felt worse after rehab. Follow today’s guidance.",
  fail_next_day_response_worse: "Your injury felt worse the next day. Follow today’s guidance.",
  fail_worsening_reported: "Loading is held after a worse response. Follow today’s guidance.",
  shoulder_nontraumatic_cuff_not_reported: "Confirm what your clinician described in Edit injury. This starter is for non-traumatic rotator cuff tendinopathy without a tear.",
  shoulder_conflicting_or_unsupported_presentation: "Your shoulder details include another presentation or a concern needing assessment. Follow your current restrictions.",
  shoulder_loading_severity_not_supported: "Your current injury severity does not support this shoulder starter.",
  during_response_worse: "Your injury felt worse after rehab. Follow today’s guidance.",
  next_day_response_worse: "Your injury felt worse the next day. Follow today’s guidance.",
};

type RehabDecision = NonNullable<InjuryFlagRecord["rehab_decision"]>;

const SETBACK_CODES = new Set(["unresolved_injury_checkin_setback", "unresolved_historical_negative_response"]);
const DURING_CODES = new Set(["during_response_not_reported", "no_reviewed_response_group", "during_response_not_sure"]);
const NEXT_DAY_CODES = new Set(["next_day_response_not_yet_known", "next_day_response_not_reported", "next_day_response_not_sure"]);
const WORK_CODES = new Set(["no_reviewed_stage_exposure", "no_defined_dose_completed"]);
const DAY_FORMAT = new Intl.DateTimeFormat("en-GB", { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" });

function formatDay(day: string | null | undefined): string | null {
  const date = day ? new Date(`${day}T12:00:00Z`) : null;
  return date && !Number.isNaN(date.getTime()) ? DAY_FORMAT.format(date).replace(",", "") : null;
}

function unmetCodes(decision: RehabDecision): string[] {
  const next = decision.progression?.next_transition;
  return [...(next?.reason_codes ?? []), ...(next?.requirements ?? [])
    .filter(item => !["pass", "not_applicable"].includes(item.status)).map(item => item.reason_code)];
}

/** One next step for rehab-response checks, matched to today's rehab state so the
 * card never says "log today's rehab" beside "Done for today". */
export function rehabResponseStep(decision: RehabDecision): string | null {
  const codes = unmetCodes(decision);
  const setback = codes.some(code => SETBACK_CODES.has(code));
  const needsDuring = codes.some(code => DURING_CODES.has(code));
  const needsNextDay = codes.some(code => NEXT_DAY_CODES.has(code));
  const needsWork = codes.some(code => WORK_CODES.has(code));
  if (!setback && !needsDuring && !needsNextDay && !needsWork) return null;
  const schedule = decision.schedule;
  const nextDay = formatDay(schedule?.next_due_day);
  switch (schedule?.state) {
    case "due":
      return "Complete rehab on Today, then record how it felt.";
    case "already_completed":
      if (needsDuring) return "Record how rehab felt on Today.";
      if (needsNextDay) return "Answer the follow-up on Today tomorrow.";
      return setback
        ? `Rehab before your last Better doesn’t count. ${nextDay ? `Next rehab ${nextDay}` : "Do your next rehab"}, then say how it felt.`
        : null;
    case "recovery_day":
    case "deferred":
      if (needsNextDay && !setback) return `Answer the rehab follow-up on Today. Next rehab ${nextDay ?? "soon"}.`;
      return `Next rehab ${nextDay ?? "soon"}. After it, say how it felt.`;
    default:
      return null;
  }
}

export function rehabSafetyHold(decision: RehabDecision): string | null {
  const next = decision.progression?.next_transition;
  // A next stage UNLXCK doesn't offer can't be "on hold": its checks don't apply.
  const checked = next?.target_stage_live === false ? undefined : next;
  const codes = [...(decision.progression?.reason_codes ?? []), ...decision.reason_codes,
    ...(checked?.reason_codes ?? []), ...(checked?.requirements ?? [])
      .filter(item => !["pass", "not_applicable"].includes(item.status)).map(item => item.reason_code)];
  const reason = codes.find(code => /worse|worsening|setback|negative|safety_hold|stopped|medical/.test(code) && REASONS[code]);
  if (reason && SETBACK_CODES.has(reason)) return rehabResponseStep(decision) ?? REASONS[reason];
  return reason ? REASONS[reason] : null;
}

/** Explain the engine's recorded entry route, never infer it from logged work. */
export function rehabEntryExplanation(decision: RehabDecision): string | null {
  const stage = decision.stage;
  if (decision.outcome !== "prescribed_rehab" || !stage || rehabSafetyHold(decision)) return null;
  if (stage === "load" && decision.progression?.entry_basis === "reported_clinician_permission") {
    return "LOAD follows your reported clinician advice. RESTORE completion isn’t needed.";
  }
  const index = STAGES.indexOf(stage);
  if (index > 0 && !decision.progression?.entry_basis && decision.progression?.reason_codes?.includes(
    `transition_met:${STAGES[index - 1]}->${stage}`)) {
    return `You meet the checks for this ${stage.toUpperCase()} exercise.`;
  }
  return null;
}

/** Presentation only. Availability and eligibility always come from the engine. */
export function rehabNextStep(decision: RehabDecision, coach = false): string | null {
  const safety = rehabSafetyHold(decision);
  if (safety) return coach ? "Progression is on hold. Follow the athlete’s current restrictions." : `Progression is on hold. ${safety}`;
  const next = decision.progression?.next_transition;
  if (!next) return null;
  const codes = [...next.reason_codes, ...(next.requirements ?? [])
    .filter(item => !["pass", "not_applicable"].includes(item.status)).map(item => item.reason_code)];
  // Never present logging/permission requirements as a way to publish content.
  if (!next.target_stage_live) {
    const unavailable = `${(LABELS[next.to_stage] ?? "Next-stage").toUpperCase()} exercises aren’t available for this injury in UNLXCK yet.`;
    return unavailable;
  }
  if (next.status === "closed") return coach ? "Progression is on hold for this injury." : "Progression is on hold for this injury. Follow today’s rehab and your limits.";
  if (next.status === "met") return coach ? "The athlete has met the checks for the next stage." : "Follow the permitted exercise shown in Today.";
  if (coach) {
    if (codes.some(code => WORK_CODES.has(code))) return "The athlete still needs to complete this stage’s rehab.";
    if (codes.some(code => DURING_CODES.has(code))) return "Waiting for the athlete’s response after rehab.";
    if (codes.some(code => NEXT_DAY_CODES.has(code))) return "Waiting for the athlete’s next-day check-in.";
    return "The next stage still needs checks.";
  }
  const responseStep = rehabResponseStep(decision);
  if (responseStep) return responseStep;
  // Specific selector blockers take precedence over its general content message.
  const reason = ["target_equipment_unavailable", "rehabilitation_loading_not_reported"]
    .find(code => codes.includes(code)) ?? codes.find(code => REASONS[code]);
  return reason ? REASONS[reason] : "Follow today’s rehab. The next stage still needs checks.";
}

function progressionChecks(decision: RehabDecision) {
  const requirements = decision.progression?.next_transition?.requirements ?? [];
  // A single blocker can affect several checks. Show and count it once.
  return requirements.filter((item, index) => {
    const explanation = REASONS[item.reason_code];
    return item.status === "pass" || item.status === "not_applicable" || !explanation
      || !requirements.slice(0, index).some(previous => previous.status !== "pass"
        && previous.status !== "not_applicable" && REASONS[previous.reason_code] === explanation);
  });
}

function progressionTally(decision: RehabDecision): string | null {
  const next = decision.progression?.next_transition;
  if (!next?.target_stage_live || next.status === "closed") return null;
  const applicable = progressionChecks(decision).filter(item => item.status !== "not_applicable");
  return applicable.length ? `${applicable.filter(item => item.status === "pass").length}/${applicable.length} progression requirements met` : null;
}

/** Availability and one next action stay visible; the row opens detailed checks. */
export function RehabProgressStatus({ decision, statusLine, summaryVisible = false, coach = false, onOpenChange }: {
  decision: RehabDecision;
  statusLine?: string | null;
  summaryVisible?: boolean;
  coach?: boolean;
  onOpenChange?: (open: boolean) => void;
}) {
  const [open, setOpen] = useState(false);
  function changeOpen(value: boolean) {
    setOpen(value);
    onOpenChange?.(value);
  }
  const stage = decision.stage;
  if (!stage || !STAGES.includes(stage)) return null;
  const next = decision.progression?.next_transition;
  const safety = rehabSafetyHold(decision);
  const entry = coach ? null : rehabEntryExplanation(decision);
  const unavailable = next && (!next.target_stage_live || next.status === "closed");
  // When the card header already shows the status sentence, this row is only
  // the way into the checks: one status line per card, never a second "on hold".
  const title = summaryVisible && next ? "Progression checks"
    : safety ? "Progression · On hold" : next ? `${LABELS[next.to_stage] ?? "Next stage"} · ${!next.target_stage_live ? "Unavailable in UNLXCK" : next.status === "met" ? "Available" : "On hold"}` : null;
  const nextStep = rehabNextStep(decision, coach);
  const tally = progressionTally(decision);
  const checks = progressionChecks(decision);
  // One next action: the first unmet check, else the transition's own blocker.
  const nextAction = coach ? nextStep : rehabResponseStep(decision) ?? [...checks.filter(item => item.status === "fail" || item.status === "unknown").map(item => item.reason_code),
    ...(next?.reason_codes ?? [])].map(code => REASONS[code]).find(Boolean) ?? null;
  if (summaryVisible && !next && !statusLine) return null;
  if (!title && !statusLine && !entry) return null;
  const content = <>
    <span className="injury-progress-main">
      {title ? <span className="injury-progress-title">{title}</span> : null}
      {!summaryVisible && nextStep ? <span className="injury-progress-status">{nextStep}</span> : null}
      {!next && entry ? <span className="injury-progress-status">{entry}</span> : null}
      {statusLine ? <span className="injury-progress-status injury-progress-schedule">{statusLine}</span> : null}
    </span>
    {next ? <InjuryChevron /> : null}
  </>;
  return <>
    {next ? <button type="button" className="injury-progress" aria-haspopup="dialog"
      aria-label={`${title}${nextStep ? `. ${nextStep}` : ""}${entry ? `. ${entry}` : ""}${statusLine ? `. ${statusLine}` : ""}. Progression requirements`}
      onClick={() => changeOpen(true)}>{content}</button>
      : <div className="injury-progress">{content}</div>}
    {open && next ? <InjuryDetailSheet title="Progression requirements" onClose={() => changeOpen(false)}>
      <div className="injury-sheet-body">
        <p className="injury-sheet-lead">{LABELS[stage]} → {LABELS[next.to_stage] ?? "Next stage"}</p>
        {tally ? <p className="muted">{tally}</p> : null}
        {unavailable ? <p className="muted">{nextStep}</p>
          : nextAction ? <p className="injury-requirements-next"><strong>Next:</strong> {nextAction}</p> : null}
        {!unavailable ? <ul className="injury-requirements">{checks.map(item => <li key={item.requirement_id} data-status={item.status}>
          <div><strong><span aria-hidden="true" className="injury-requirement-mark">{item.status === "pass" ? "✓" : item.status === "not_applicable" ? "–" : "○"}</span>{coach && item.kind === "during_session_response" ? "Athlete’s response after rehab" : REQUIREMENTS[item.kind] ?? "Progression check"}</strong>
            <span>{item.status === "pass" ? "Done" : item.status === "not_applicable" ? "Not needed" : item.status === "fail" ? "On hold" : "Waiting"}</span></div>
        </li>)}</ul> : null}
        <RehabHistory decision={decision} />
      </div>
    </InjuryDetailSheet> : null}
  </>;
}

export function RehabHistory({ decision }: { decision: RehabDecision }) {
  return decision.recent_log?.length ? <div className="injury-recent-log">
          <p className="injury-sheet-caption">Recent</p>
          <ul>{decision.recent_log.map((entry, index) => <li key={`${entry.kind}-${entry.date}-${index}`}>
            <span className="muted">{formatDay(entry.date) ?? entry.date}</span>{" "}
            {entry.kind === "rehab"
              ? <>{entry.label} · Felt: {entry.felt} · Next day: {entry.next_day}{entry.counts === false
                ? <small className="muted"> · doesn’t count</small> : null}</>
              : <>Injury: {entry.label}</>}
          </li>)}</ul>
        </div> : null;
}

/** The stages this injury can reach in UNLXCK. The engine's published stages
 * are a prefix of the ladder; the current stage is always included. Without
 * that information every stage is shown, as before. */
function reachableStages(decision: InjuryFlagRecord["rehab_decision"]): readonly (typeof STAGES)[number][] {
  const stage = decision?.stage;
  const live = decision?.live_stages?.filter(value => STAGES.includes(value));
  if (!live?.length) return STAGES;
  const count = Math.max(live.length, stage && STAGES.includes(stage) ? STAGES.indexOf(stage) + 1 : 0);
  return STAGES.slice(0, count);
}

/** The stage at a glance for an injury's summary row: "Restore", a meter of
 * the stages this injury can reach, and where it goes next. Null when there
 * is no stage. */
export function RehabStageMeter({ decision, compact = false, coach = false }: { decision: InjuryFlagRecord["rehab_decision"]; compact?: boolean; coach?: boolean }) {
  const stage = decision?.stage;
  if (!decision || !stage || !STAGES.includes(stage)) return null;
  const current = STAGES.indexOf(stage);
  const stages = reachableStages(decision);
  const entry = compact || coach ? null : rehabEntryExplanation(decision);
  const nextStep = compact ? null : rehabNextStep(decision, coach);
  const tally = compact ? null : progressionTally(decision);
  return <><span className="injury-stage-meter">
    <span className="injury-stage-meter-steps" aria-hidden={compact || undefined}>
      {stages.map((value, index) => <span key={value} data-complete={index < current}
        data-current={index === current || undefined}>
        {!compact ? <><span className="injury-stage-name">{LABELS[value]}</span>
          <span className="sr-only"> · {index < current ? "Completed" : index === current ? "Current" : "Upcoming"}</span></> : null}
      </span>)}
    </span>
    {!compact ? <span className="injury-stage-meter-text">
      <strong>{rehabStageLabel(decision, true)}</strong>
      <span className="sr-only">{stages.map(value => value.toUpperCase()).join(" → ")}. Future stages depend on published exercises and eligibility.</span>
      {tally ? <span>{tally}</span> : null}
      {entry ? <span className="injury-stage-entry">{entry}</span> : null}
      {nextStep ? <span>{nextStep}</span> : null}
    </span> : null}
  </span>
    {!compact ? <details className="injury-stage-guide">
      <summary>What do the stages mean?</summary>
      <dl>
        {STAGES.map(value => <div key={value} data-available={stages.includes(value)}><dt>{LABELS[value]}</dt>
          <dd>{STAGE_MEANINGS[value]}{stages.includes(value) ? null : " Not available for this injury yet."}</dd></div>)}
      </dl>
    </details> : null}
  </>;
}

export function rehabStageLabel(decision: InjuryFlagRecord["rehab_decision"], withPosition = false): string | null {
  const stage = decision?.stage;
  if (!stage || !STAGES.includes(stage)) return null;
  return withPosition ? `${LABELS[stage]} · Stage ${STAGES.indexOf(stage) + 1}/${reachableStages(decision).length}` : LABELS[stage];
}
