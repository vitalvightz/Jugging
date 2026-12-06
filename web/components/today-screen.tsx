"use client";

import { useSeenOnce } from "@/components/once-hint";

import Link from "next/link";
import { TrainingHabitLog } from "@/components/training-habit-log";
import { useEffect, useMemo, useRef, useState } from "react";
import { ARRIVING_PLAN_PARAM } from "@/lib/generation-status-guards";
import { hasProgrammeArrival, consumeProgrammeArrival, PROGRAMME_ARRIVAL_EVENT, programmeArrivalHeadline } from "@/lib/programme-arrival";
import styles from "./today-screen.module.css";

import { useAppSession } from "@/components/auth-provider";
import { EnableRemindersRow } from "@/components/today/enable-reminders-row";
import { useConnectivity, useOnReconnect } from "@/components/connection-status-banner";
import { hasHealthDataConsent } from "@/lib/compliance";
import { getNutritionCurrent } from "@/lib/api";
import { ContextualFeedback } from "@/components/feedback/contextual-feedback";
import { Skeleton } from "@/components/skeleton";
import { formatTrainingDay } from "@/components/today/format";
import { AutoHeight } from "@/components/today/auto-height";
import { TodayDecisionPanel } from "@/components/today/today-decision-panel";
import { TodayInjuryManager, type TrainingSummary } from "@/components/today/today-injury-manager";
import { DailyWatchPreview } from "@/components/today/daily-watch-preview";
import { campNoteFor } from "@/lib/loading-tips";
import type { PlanRequest } from "@/lib/types";
import { TodayReadinessForm } from "@/components/today/today-readiness-form";
import { TodayRiskWatch } from "@/components/today/today-risk-watch";
import { StandaloneRehab } from "@/components/today/standalone-rehab";
import { SkinCareRoutine } from "@/components/today/skin-care-routine";
import { TodaySessionPanel } from "@/components/today/today-session-panel";
import { TodayWeighInCard } from "@/components/today/today-weigh-in-card";
import { useTodayCommand } from "@/components/today/use-today-command";
import { resolvePlanProgress } from "@/lib/camp-map";
import { isOpenOngoingPlan } from "@/lib/plan-format";
import { isCalmRehabBlock } from "@/lib/rehab-label";
import { inFinalWeeks } from "@/lib/weight-cut-status";
import { rehabExerciseTarget } from "@/lib/rehab-exercise-guide";
import { rehabReservedBySession } from "@/components/today/injury-care-status";
import {
  getDistinctTodayRiskWatch,
  getPlanFreeGuidanceBanner,
  getSupplementaryRiskWatch,
  hasActivePlan,
  resolveTodayDecision,
  shouldShowTodayCheckin,
  getSessionTitle,
  getTodayVerdictHeadline,
  withoutInjuryTrackingReminder,
  type TodayDecisionTone,
} from "@/lib/today-authoritative";
import type { NutritionWorkspaceState } from "@/lib/types";

// Same window Plan Detail allows a just-saved plan (5 reads, 1.5s apart).
const ARRIVAL_MAX_REREADS = 4;
const ARRIVAL_REREAD_DELAY_MS = 1500;

function TodayLoadingState() {
  return (
    <div className={`today-page ${styles.loading}`} aria-busy="true" aria-label="Loading Today">
      {/* The shape of the slim verdict line: a short kicker and a headline. */}
      <section className={`panel today-shell ${styles.command}`} aria-hidden="true">
        <Skeleton variant="text" width={140} height={11} />
        <Skeleton variant="text" width="55%" height={18} />
      </section>
      <section className={`panel ${styles.loadingSession}`} aria-hidden="true" />
    </div>
  );
}

type TileIconName = "check" | "clock" | "pulse" | "injury" | "plan" | "history" | "timer";

const TILE_ICON_PATHS: Record<TileIconName, string> = {
  check: "M7 12.5l3.2 3.2L17 9",
  clock: "M12 7.5V12l3 2",
  pulse: "M5 12h3l2-4 4 8 2-4h3",
  injury: "M12 7v6M12 16.5v.5",
  plan: "M7 7h10M7 12h10M7 17h6",
  history: "M5 12a7 7 0 107-7 7 7 0 00-5 2.1M5 5v3h3M12 8.5V12l2.5 1.5",
  timer: "M12 13V9.5M9.5 3h5M12 21a8 8 0 100-16 8 8 0 000 16z",
};

function TileIcon({ name, ring = false }: { name: TileIconName; ring?: boolean }) {
  return (
    <svg className={styles.icon} viewBox="0 0 24 24" aria-hidden="true">
      <g fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
        {ring ? <circle cx="12" cy="12" r="10" /> : null}
        <path d={TILE_ICON_PATHS[name]} />
      </g>
    </svg>
  );
}

const VERDICT_ICON: Record<TodayDecisionTone, TileIconName> = {
  green: "check",
  amber: "clock",
  red: "injury",
  neutral: "clock",
};

/** The lead of Today: a tone badge, the day, and one short verdict. Compact,
 * it is a single slim line over the check-in it introduces. */
function TodayVerdict({ tone, kicker, title, line, compact = false }: {
  tone: TodayDecisionTone;
  kicker: string;
  title: string;
  line?: string;
  compact?: boolean;
}) {
  if (compact) {
    // Only the small tone-coloured line ("Sun 18 Oct · Check-in due").
    return (
      <div className={styles.verdictCompact}>
        <h1 className="sr-only">Today</h1>
        <h2 className={styles.verdictKicker} data-verdict>{kicker}</h2>
      </div>
    );
  }
  return (
    <div className={styles.verdict}>
      <h1 className="sr-only">Today</h1>
      <span className={styles.verdictBadge} aria-hidden="true">
        <TileIcon name={VERDICT_ICON[tone]} />
      </span>
      <div className={styles.verdictText}>
        {kicker ? <p className={styles.verdictKicker}>{kicker}</p> : null}
        <h2 className={styles.verdictTitle} data-verdict>{title}</h2>
      </div>
      {line ? <p className={styles.verdictLine}>{line}</p> : null}
    </div>
  );
}

export function TodayScreen() {
  const [, dismissPlanHint] = useSeenOnce("discovery-full-plan-seen");
  const { session, me } = useAppSession();
  const token = session?.access_token ?? null;
  const {
    state,
    structuredPlan,
    planSchedule,
    rehabLabelPolicy,
    exerciseMedia,
    isLoading,
    isRefreshing,
    presentationPending,
    error,
    refresh,
    patchSession,
  } = useTodayCommand(token);
  const { offline: isOffline } = useConnectivity();
  useOnReconnect(() => void refresh(), Boolean(error));

  const activePlan = state?.active_plan ?? {};
  const openOngoing = isOpenOngoingPlan(activePlan.fight_date);
  const planTitle = activePlan.name?.trim() || (openOngoing ? "Open training plan" : "Active fight camp");
  const hasPlan = hasActivePlan(activePlan);
  const trainingDate = state?.today.training_day;
  const [watchSessionDay, setWatchSessionDay] = useState<string>();
  const [savingWatch, setSavingWatch] = useState(false);
  const [feedbackOpen, setFeedbackOpen] = useState(false);
  const [watchRevealDay, setWatchRevealDay] = useState<string>();
  const day = trainingDate && /^\d{4}-\d{2}-\d{2}$/.test(trainingDate) ? new Date(`${trainingDate}T12:00:00`) : null;
  const progress = !openOngoing && day && !Number.isNaN(day.getTime()) ? resolvePlanProgress(structuredPlan, day) : null;
  const weekLabel = progress?.matchType === "calendar" && progress.currentWeekPos !== null
    ? ` · Week ${progress.currentWeekPos + 1} of ${progress.weekCount}` : "";
  // Readiness answers are health data. Without a plan the check-in is only
  // offered with consent; the planned check-in keeps its existing behaviour
  // (the server enforces consent for both).
  const canCheckIn = hasPlan || hasHealthDataConsent(me);
  const watchJustSaved = Boolean(trainingDate && watchRevealDay === trainingDate);
  const showCheckin = state && canCheckIn && !watchJustSaved ? shouldShowTodayCheckin(state) : false;
  // Weight-to-target in a dated camp's final weeks. Weigh-ins are health data
  // and under-18s have no weight-cut feature, so both gate it.
  const showWeighIn = Boolean(token && hasPlan && !openOngoing && activePlan.fight_date && trainingDate
    && inFinalWeeks(activePlan.fight_date, trainingDate) && me && !me.profile.is_minor && hasHealthDataConsent(me));
  const [nutrition, setNutrition] = useState<NutritionWorkspaceState | null>();
  useEffect(() => {
    if (!showWeighIn || !token) return;
    let active = true;
    getNutritionCurrent(token)
      .then(workspace => { if (active) setNutrition(workspace); })
      .catch(() => { if (active) setNutrition(null); });
    return () => { active = false; };
  }, [showWeighIn, token]);
  // Settle the optional card before the initial reveal, rather than inserting
  // it above an already-mounted session. Refreshes keep the loaded page intact.
  const nutritionPending = showWeighIn && nutrition === undefined;
  const trainingDayLabel = useMemo(
    () => formatTrainingDay(state?.today.training_day),
    [state?.today.training_day],
  );

  // One object per loaded Today state: an injury save compares the one it
  // started with against the refreshed one to say what changed, if anything.
  const trainingSummary = useMemo((): TrainingSummary | null => {
    if (!state) return null;
    const decision = resolveTodayDecision(state);
    return {
      tier: decision.authoritativeTier,
      held: decision.blocksCurrentSession,
      // The revision covers the whole prescription; only today's session counts.
      prescription: decision.sessionIsToday ? state.live_prescription?.revision ?? "" : "",
    };
  }, [state]);
  const mergedExerciseMedia = useMemo(
    () => ({ ...exerciseMedia, ...state?.exercise_media }),
    [exerciseMedia, state?.exercise_media],
  );

  // Arriving from a just-built plan (?plan=<id>): the saved plan can briefly
  // lag its completion event. Re-read a few times instead of showing a
  // plan-free Today, then fall back to the plan page, which has its own retry.
  const [arrivingPlanId] = useState<string | null>(() =>
    typeof window === "undefined" ? null : new URLSearchParams(window.location.search).get(ARRIVING_PLAN_PARAM));
  const [offeredPlanId, setOfferedPlanId] = useState<string | null>(null);
  const activeArrivalId = state?.active_plan?.id ?? null;
  useEffect(() => {
    const check = () => {
      if (activeArrivalId && hasProgrammeArrival(activeArrivalId)) setOfferedPlanId(activeArrivalId);
    };
    const onCompletion = () => { check(); void refresh(); };
    check();
    window.addEventListener(PROGRAMME_ARRIVAL_EVENT, onCompletion);
    return () => window.removeEventListener(PROGRAMME_ARRIVAL_EVENT, onCompletion);
  }, [activeArrivalId, refresh]);
  const arrivalConfirmed = useRef<string | null>(null);
  const [arrivalAction, setArrivalAction] = useState<HTMLButtonElement | null>(null);
  const arrivalWeeks = structuredPlan?.weeks?.length ?? 0;
  const arrivalMetadata = programmeArrivalHeadline(arrivalWeeks, openOngoing,
    structuredPlan?.plan_metadata?.sport, structuredPlan?.athlete_context?.sport_profile);
  const showProgrammeArrival = Boolean(offeredPlanId && offeredPlanId === state?.active_plan?.id
    && !isLoading && !error && !presentationPending && structuredPlan && arrivalMetadata);
  useEffect(() => {
    if (!showProgrammeArrival || !offeredPlanId) return;
    // Effects run after the matching plan's summary is committed to the DOM.
    if (arrivalConfirmed.current !== offeredPlanId && consumeProgrammeArrival(offeredPlanId)) arrivalConfirmed.current = offeredPlanId;
    const sessionPanel = document.getElementById("today-session");
    const updateAction = () => {
      const action = Array.from(sessionPanel?.querySelectorAll<HTMLButtonElement>(".today-session-actions button.cta") ?? [])
        .find(button => !button.disabled && /^(start|resume)\b/i.test(button.textContent?.trim() ?? ""));
      setArrivalAction(action ?? null);
    };
    // The session owns its controls (including local timer/resume state).
    const observer = new window.MutationObserver(updateAction);
    if (sessionPanel) observer.observe(sessionPanel, { childList: true, subtree: true, attributes: true, attributeFilter: ["disabled"] });
    const frame = window.requestAnimationFrame(updateAction);
    return () => { observer.disconnect(); window.cancelAnimationFrame(frame); };
  }, [showProgrammeArrival, offeredPlanId, state, presentationPending]);
  const arrivalReads = useRef(0);
  const awaitingArrivingPlan = Boolean(arrivingPlanId && state && state.active_plan?.id !== arrivingPlanId);
  useEffect(() => {
    if (!arrivingPlanId || !state || isRefreshing) return;
    if (state.active_plan?.id === arrivingPlanId) {
      const params = new URLSearchParams(window.location.search);
      if (params.has(ARRIVING_PLAN_PARAM)) {
        params.delete(ARRIVING_PLAN_PARAM);
        const query = params.toString();
        window.history.replaceState(window.history.state, "", `${window.location.pathname}${query ? `?${query}` : ""}${window.location.hash}`);
      }
      return;
    }
    if (arrivalReads.current >= ARRIVAL_MAX_REREADS) {
      // Rare fallback; a full load keeps Today free of a router dependency.
      window.location.replace(`/plans/${encodeURIComponent(arrivingPlanId)}`);
      return;
    }
    arrivalReads.current += 1;
    const timer = window.setTimeout(() => void refresh(), ARRIVAL_REREAD_DELAY_MS);
    return () => window.clearTimeout(timer);
  }, [arrivingPlanId, state, isRefreshing, refresh]);

  if (isLoading || awaitingArrivingPlan || nutritionPending) {
    return <TodayLoadingState />;
  }
  if (error && (!state || /unauthorized|forbidden|not authenticated/i.test(error))) {
    const isAccessIssue = /unauthorized|forbidden|not authenticated/i.test(error);
    return (
      <section className="panel today-shell today-error-state">
        <div className="today-hero-copy">
          <p className="kicker">Today command feed</p>
          <h1>
            {isAccessIssue
              ? "Access is locked"
              : isOffline
                ? "You’re offline."
                : "Today didn’t load"}
          </h1>
          <p className="muted" role="alert">
            {isAccessIssue
              ? "Sign in with an active athlete account to unlock Today."
              : isOffline
                ? "Your saved training hasn’t changed. Today reloads the moment you reconnect."
                : "The live Today feed did not respond. Your saved training has not changed."}
          </p>
          {process.env.NODE_ENV !== "production" ? (
            <p className="today-error-detail">Technical detail: {error}</p>
          ) : null}
        </div>
        <div className="today-action-row">
          <button type="button" className="cta" onClick={() => void refresh()}>
            Try again
          </button>
          <Link href="/plans" className="secondary-button">
            Open Plans
          </Link>
          <Link href="/" className="ghost-button">
            Overview
          </Link>
        </div>
      </section>
    );
  }

  // A missing feed is never read as "no plan" or "no injuries".
  if (!state) {
    return <TodayLoadingState />;
  }
  const resolvedDecision = resolveTodayDecision(state);
  // D-0 is a state, not a session: no session card, no log or repeat actions.
  const fightDay = hasPlan && Boolean(state.today.fight_day);
  const availableRehabInjuries = new Set((state.open_injuries ?? []).filter(injury => {
    const decision = injury.rehab_decision;
    return decision?.outcome === "prescribed_rehab" && (decision.schedule?.state === "due"
      || (state.live_prescription?.session.completion_status ?? state.today.completion_status) === "started" && rehabReservedBySession(injury));
  }).map(injury => injury.id));
  // Keep exact prescribed exercise targets stable through a refresh.
  const rehabBlocks = !fightDay && (hasPlan ? resolvedDecision.sessionIsToday : Boolean(state.live_prescription?.rehab_only)) && !error
    && !state.live_prescription?.safety_hold
    && !["done", "modified", "skipped"].includes(state.live_prescription?.session.completion_status ?? state.today.completion_status)
    ? (state.live_prescription?.session.blocks ?? []).filter(block => rehabExerciseTarget(block)
      && availableRehabInjuries.has(block.injury_id ?? "")) : [];
  const supplementaryRisks = getSupplementaryRiskWatch(
    state.risk_watch,
    resolvedDecision,
  );
  const visibleTriggerLabels =
    resolvedDecision.displayTier === "preview" && !resolvedDecision.currentGuidanceBanner
      ? []
      : state.today.recommendation_trigger_labels;
  const openInjuryCount = state.open_injuries?.length ?? 0;
  const commandRisks = withoutInjuryTrackingReminder(
    getDistinctTodayRiskWatch(supplementaryRisks, visibleTriggerLabels),
    openInjuryCount,
  );
  // With no programme there is no session to preview: the lead is today's
  // readiness, an injury hold or a safety notice, worded without a session.
  const decisionBanner = hasPlan
    ? resolvedDecision.currentGuidanceBanner ?? resolvedDecision.banner
    : getPlanFreeGuidanceBanner(state, resolvedDecision);
  // The verdict: one tone, the day, one short headline. Any decision is a
  // status, so it folds to a slim line with its reasoning behind a tap; the
  // check-in, when due, always sits inside this card.
  const restDay = hasPlan && !fightDay && !resolvedDecision.sessionIsToday;
  const verdictBanner = decisionBanner && decisionBanner.displayState !== "preview" ? decisionBanner : null;
  const verdictTone: TodayDecisionTone = verdictBanner?.tone ?? (showCheckin ? "amber" : "neutral");
  const verdictTitle = verdictBanner ? getTodayVerdictHeadline(verdictBanner)
    : showCheckin ? "Check-in due" : fightDay ? "Fight day" : restDay ? "Rest day" : "Today";
  const dayLabel = trainingDayLabel === "Today" ? "" : trainingDayLabel.replace(/\s\d{4}$/, "");
  const dayState = fightDay ? "Fight day" : showCheckin ? "Check-in due" : restDay ? "Rest day" : hasPlan ? `${planTitle}${weekLabel}` : "";
  const verdictKicker = [dayLabel, dayState].filter(Boolean).join(" · ");
  const collapsed = Boolean(verdictBanner);
  // Keep concrete instructions on the verdict. A full stop already rules
  // out every kind of training, but care instructions still matter.
  const normalizeAdvice = (value = "") => value.trim().replace(/[.!]+$/, "").toLowerCase();
  const fullStop = verdictBanner?.displayState === "stop" || verdictBanner?.displayState === "no_training";
  const summaryTone = verdictBanner?.tone;
  const action = verdictBanner?.action?.trim() ?? "";
  const actionKey = normalizeAdvice(action);
  const summaryAction = actionKey === normalizeAdvice(verdictTitle)
    || actionKey === "follow today's limits"
    || actionKey === "follow today's safety guidance"
    || (summaryTone === "green" && actionKey === "complete today's planned session")
    || (fullStop && actionKey === "no sparring, live rounds, clinch work, hard bag work, or conditioning")
    ? "" : fullStop && actionKey === "stop training and seek medical advice" ? "Seek medical advice." : action;
  const safety = verdictBanner?.safety?.trim() ?? "";
  const summarySafety = normalizeAdvice(safety) === normalizeAdvice(summaryAction) ? "" : safety;
  // Supplementary reasoning stays behind the verdict disclosure.
  const panelSource = verdictBanner ?? (decisionBanner?.safety ? decisionBanner : null);
  const panelBanner = panelSource && verdictBanner ? {
    ...panelSource,
    action: undefined,
    safety: undefined,
    detail: [actionKey, normalizeAdvice(summaryAction), normalizeAdvice(verdictTitle), normalizeAdvice(safety)]
      .includes(normalizeAdvice(panelSource.detail)) ? "" : panelSource.detail,
  } : panelSource;
  const calmRehab = Boolean(state.live_prescription?.session.blocks?.length
    && state.live_prescription.session.blocks.every(isCalmRehabBlock));
  const guidance = error || !panelBanner ? null : (
    // A refresh marks the guidance stale in place rather than collapsing it.
    <AutoHeight className={styles.decision}>
      <div className={styles.decisionBody} data-refreshing={isRefreshing ? "true" : undefined} aria-busy={isRefreshing || undefined}>
        <TodayDecisionPanel
          banner={calmRehab
            ? { ...panelBanner, action: panelBanner.action?.replace(/rehab/gi, "guidance"), detail: panelBanner.detail.replace(/rehab/gi, "guidance") }
            : panelBanner}
          compactPreview={resolvedDecision.hasSession && !resolvedDecision.currentGuidanceBanner}
          tier={resolvedDecision.currentGuidanceBanner ? resolvedDecision.authoritativeTier : resolvedDecision.displayTier}
          triggers={state.today.recommendation_trigger_labels}
          safetyChecks={state.today.recommendation_safety_checks}
          context={state.today.recommendation_context_labels}
          sources={resolvedDecision.currentGuidanceBanner
            ? state.today.recommendation_sources?.filter((source) => source !== "today's planned session")
            : state.today.recommendation_sources}
          confidenceNote={state.today.recommendation_confidence_note}
          headless
          flatEvidence={collapsed}
        />
      </div>
    </AutoHeight>
  );
  const riskWatch = <TodayRiskWatch risks={commandRisks} hasActiveInjury={openInjuryCount > 0} />;
  // Green needs no reasoning to expand: a static line, with the one way to
  // say "this doesn't fit" kept beside it. Amber and red keep their guidance.
  const staticVerdict = collapsed && verdictTone === "green";
  const showFeedback = hasPlan && !fightDay && !error && collapsed && resolvedDecision.recommendationState !== "not_checked_in";
  const feedback = showFeedback ? (
    <ContextualFeedback
      key={`daily-feedback-${state.active_plan?.id ?? "none"}-${state.today.training_day}`}
      token={token ?? ""}
      surface="daily_recommendation"
      className="today-feedback-card"
    />
  ) : null;
  const checkinForm = (
    <TodayReadinessForm
      embedded
      plan={hasPlan ? activePlan : undefined}
      token={token ?? ""}
      sessionTitle={hasPlan && resolvedDecision.hasSession ? getSessionTitle(state.today.next_session) : undefined}
      warnings={state.today.warnings}
      onSavingChange={state.today.daily_watch && !state.today.daily_watch_unlocked ? setSavingWatch : undefined}
      onSaved={state.today.daily_watch && !state.today.daily_watch_unlocked ? setWatchRevealDay : undefined}
      onRefresh={refresh}
    />
  );
  // The page follows the athlete's day: today's session leads a training day
  // (the Watch follows it), the Watch leads a rest day, and once the session
  // is logged its accomplishment leads, ahead of the next session.
  const completion = state.today.completion_status;
  const sessionLogged = hasPlan && !fightDay && (completion === "done" || completion === "modified");
  const watchAfterSession = resolvedDecision.useSafeReplacement
    || (resolvedDecision.sessionIsToday && !sessionLogged && completion !== "skipped");
  // Settle the form before centering an earned Watch so the lock stays in view.
  const readinessForm = state.today.daily_watch && (showCheckin || watchJustSaved || state.today.daily_watch_unlocked) ? (
    <DailyWatchPreview key={`${me?.profile.athlete_id ?? ""}:${state.today.training_day}:${state.today.daily_watch.fight_iq?.key ?? state.today.daily_watch.education?.key ?? ""}`} athleteId={me?.profile.athlete_id}
      day={state.today.training_day} watch={state.today.daily_watch}
      onPreviewSession={state.today.daily_watch_unlocked && hasPlan && !fightDay && !state.today.daily_watch.is_recovery_day && resolvedDecision.hasSession && resolvedDecision.sessionIsToday
        ? () => setWatchSessionDay(state.today.training_day) : undefined}
      locked={!watchJustSaved && !state.today.daily_watch_unlocked}
      saving={savingWatch && !watchJustSaved} justSaved={watchJustSaved}
      note={me?.profile.athlete_id ? campNoteFor(me.latest_intake as PlanRequest | null, {
        tier: state.today.decision_tier ?? "not_checked_in", recoveryDay: state.today.daily_watch.is_recovery_day,
        day: state.today.training_day, athleteId: me.profile.athlete_id,
      }) : null} />
  ) : null;
  const sessionPanel = fightDay ? null : hasPlan ? (
    <TodaySessionPanel
      watchPreviewOpen={watchSessionDay === state.today.training_day && state.today.daily_watch_unlocked === true && resolvedDecision.sessionIsToday}
      onCloseWatchPreview={() => setWatchSessionDay(undefined)}
      state={state}
      structuredPlan={structuredPlan}
      rehabLabelPolicy={rehabLabelPolicy}
      exerciseMedia={mergedExerciseMedia}
      planSchedule={planSchedule}
      painReasonAllowed={hasHealthDataConsent(me)}
      athleteSports={me?.profile.technical_style}
      token={token ?? ""}
      onRefresh={refresh}
      athleteFullName={me?.profile.full_name}
      commandUnavailable={Boolean(error)}
      presentationPending={presentationPending}
      onPlanSessionChanged={patchSession}
      professionalStatus={me?.profile.professional_status}
    />
  ) : <StandaloneRehab key={state.live_prescription?.session.session_id ?? "rehab"} state={state} token={token ?? ""} unavailable={Boolean(error)} refreshing={isRefreshing} onRefresh={refresh} />;

  return (
    <div className="today-page">
      {error ? (
        <section className="panel" role="alert">
          <p>Today couldn’t refresh. Your entries are safe. Refresh before starting or saving a session.</p>
          <button type="button" className="secondary-button" onClick={() => void refresh()}>Try again</button>
        </section>
      ) : null}
      <section className={`panel today-shell ${styles.command} ${styles.contentReveal}`} data-tone={verdictTone}
        data-flat={collapsed && !showCheckin ? "" : undefined}>
        {/* Whatever the card holds, a refresh says so in one place. */}
        {isRefreshing ? <p role="status" className={styles.refreshBadge}>Updating Today…</p> : null}
        {showProgrammeArrival ? (
          <div className={styles.hero}>
            <div className="today-hero-copy">
              <div className={styles.programmeArrival}>
                <p className={styles.arrivalTitle}><TileIcon name="check" ring />{openOngoing ? "Programme ready" : "Your camp is ready"}</p>
                <h1 className={styles.arrivalHeadline}>{arrivalMetadata}</h1>
                <div className={styles.arrivalLinks}>
                  {arrivalAction ? <a className={`cta ${styles.arrivalStart}`} href="#today-session" onClick={event => {
                    event.preventDefault();
                    arrivalAction.scrollIntoView({ block: "center", behavior: "auto" });
                    arrivalAction.focus({ preventScroll: true });
                  }}>Go to Session</a> : null}
                  <Link href={`/plans/${activePlan.id}`} onClick={dismissPlanHint}>View Full Plan <span aria-hidden="true">→</span></Link>
                </div>
              </div>
            </div>
            {trainingDayLabel !== "Today" ? <p className={styles.heroDate}>{trainingDayLabel.replace(/\s\d{4}$/, "")}</p> : null}
          </div>
        ) : null}
        {staticVerdict ? (
          <>
            <div className={styles.status} data-refreshing={isRefreshing ? "true" : undefined} aria-busy={isRefreshing || undefined}>
              {showProgrammeArrival ? null : <h1 className="sr-only">Today</h1>}
              <p className={styles.statusText}>
                <span className={styles.verdictKicker}>{verdictKicker}</span>
                <span className={styles.collapseTitle} data-verdict>{verdictTitle}</span>
                {summaryAction ? <span className={styles.collapseAction}>{summaryAction}</span> : null}
                {summarySafety ? <span className={styles.collapseSafety}>{summarySafety}</span> : null}
              </p>
              {showFeedback ? (
                <button type="button" className={styles.statusAction} aria-expanded={feedbackOpen}
                  onClick={() => setFeedbackOpen(open => !open)}>Feel different?</button>
              ) : null}
            </div>
            {feedbackOpen ? feedback : null}
          </>
        ) : collapsed ? (
          <details className={styles.collapse}>
            <summary className={styles.collapseSummary} data-refreshing={isRefreshing ? "true" : undefined} aria-busy={isRefreshing || undefined}>
              {showProgrammeArrival ? null : <h1 className="sr-only">Today</h1>}
              <span className={styles.verdictKicker}>{verdictKicker}</span>
              <span className={styles.collapseTitle} data-verdict>{verdictTitle}</span>
              {summaryAction ? <span className={styles.collapseAction}>{summaryAction}</span> : null}
              {summarySafety ? <span className={styles.collapseSafety}>{summarySafety}</span> : null}
            </summary>
            <div className={styles.collapseBody}>
              {guidance}
              {feedback}
            </div>
          </details>
        ) : showProgrammeArrival ? null : (
          // Stale in place during a refresh, like the guidance beneath it.
          <div className={styles.decisionBody} data-refreshing={isRefreshing ? "true" : undefined} aria-busy={isRefreshing || undefined}>
            {showCheckin ? (
              <TodayVerdict compact tone={verdictTone} kicker={verdictKicker} title={verdictTitle} />
            ) : (
              <TodayVerdict tone={verdictTone} kicker={verdictKicker} title={verdictTitle}
                line={hasPlan ? undefined : "Your training, your record. Log coach-led or solo sessions."} />
            )}
          </div>
        )}
        {sessionLogged ? (
          <p className={styles.sessionCompleted}><TileIcon name="check" />Session completed</p>
        ) : null}
        {collapsed ? null : guidance}
        {riskWatch}
        {/* The check-in itself always sits inside the card that asks for it. */}
        {showCheckin && !watchJustSaved ? checkinForm : null}
      </section>

      {/* Wide screens: the session in a main column, the Watch and the
          everyday utilities beside it. Below that the wrappers dissolve and
          the page reads in one column in this same order. */}
      <div className={styles.columns}>
      <div className={styles.main}>
      {showWeighIn && nutrition ? <TodayWeighInCard token={token!} fightDate={String(activePlan.fight_date)} trainingDay={trainingDate!} workspace={nutrition} onWorkspaceChange={setNutrition} /> : null}

      {/* The session keeps one slot, so a change of order never remounts it
          (and loses a running timer); only the check-in moves around it. */}
      {watchAfterSession ? null : readinessForm}
      {/* Skin care sits beside rehab, before the session, on every day type. */}
      <SkinCareRoutine care={state.today.surface_care}
        injuries={state.open_injuries ?? []} />
      {sessionPanel}
      </div>
      <div className={styles.rail}>
      {watchAfterSession ? readinessForm : null}
      {token && me?.profile.role === "athlete"
        ? <EnableRemindersRow key={`${me.profile.athlete_id}:${token}`} token={token} athleteId={me.profile.athlete_id} /> : null}

      {/* The everyday utilities: one column on phones, one row on wide screens. */}
      <div className={styles.utilities}>
      {fightDay ? null : (
        <div id="today-training-log" className={styles.trainingLog} tabIndex={-1}>
          <TrainingHabitLog
            accessToken={token}
            state={state}
            variant={hasPlan ? "compact" : "primary"}
            onSaved={() => void refresh()}
          />
        </div>
      )}

      {/* Injury reports are health data: the server rejects them without
          consent, so a new report is never offered until it is granted. Open
          injuries stay visible regardless, with their restrictions. */}
      {token && (hasHealthDataConsent(me) || (state.open_injuries?.length ?? 0) > 0) ? (
        <TodayInjuryManager
          openInjuries={state.open_injuries ?? []}
          trainingDay={state.today.training_day}
          rehabTargets={Object.fromEntries(rehabBlocks.slice().reverse().map(block => [block.injury_id!, rehabExerciseTarget(block)!]))}
          effectiveClearance={state.effective_clinician_clearance}
          delayedPrompts={state.delayed_rehab_prompts}
          todaySafetyNoticeInjuryId={state.today.primary_safety_notice?.injury_id ?? null}
          token={token}
          healthConsentGranted={hasHealthDataConsent(me)}
          onRefresh={refresh}
          trainingSummary={trainingSummary}
        />
      ) : token ? (
        <section id="today-injury" className={`panel ${styles.injuryConsent}`} aria-labelledby="today-injury-consent-heading">
          <h2 id="today-injury-consent-heading">Injuries</h2>
          <p className="muted">Reporting an injury needs health-data consent.</p>
          <Link href="/settings#privacy" className="secondary-button">Review consent</Link>
        </section>
      ) : null}
      </div>

      {/* With a plan every quick action repeats the navigation (sidebar, tab
          bar) or the session card; only the no-plan starting points are unique. */}
      {hasPlan ? null : (
        <nav className={styles.quickActions} aria-label="Quick actions">
          <div className={styles.quickRow}>
            {(me?.plan_count ?? 0) > 0 ? (
              <Link href="/plans" className={styles.quickAction}>
                <TileIcon name="plan" />
                Choose a plan
                <span className={styles.chevron} aria-hidden="true" />
              </Link>
            ) : (
              <Link href="/quick-build" className={styles.quickAction}>
                <TileIcon name="plan" />
                Generate my S&amp;C plan
                <span className={styles.chevron} aria-hidden="true" />
              </Link>
            )}
            {/* Coach-led athletes put their coach's sessions into a plan of their own. */}
            <Link href="/plans/custom" className={styles.quickAction}>
              <TileIcon name="plan" />
              Add my plan
              <span className={styles.chevron} aria-hidden="true" />
            </Link>
          </div>
        </nav>
      )}
      </div>
      </div>
    </div>
  );
}
