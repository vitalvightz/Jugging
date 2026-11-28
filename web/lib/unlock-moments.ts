import type { XpAction } from "@/lib/xp";
import type { StreakValue } from "@/lib/xp-progress";

/**
 * Moments that earn the UNLXCK unlock animation (UnlxckMark + release haptic)
 * on their confirmation, with their priority out of 10. Everything else keeps
 * the plain toast, so the unlock stays special.
 */
export const UNLOCK_MOMENTS = {
  sessionCompleted: { score: 10, actions: ["training_logged", "planned_session_completed", "manual_training_logged", "first_session_logged"] },
  /** UNLXCK has no separate badges; its milestone awards are the badges. */
  badgeEarned: {
    score: 10,
    actions: ["training_days_10", "training_days_25", "training_days_50", "training_days_100", "phase_completed", "first_plan_completed", "camp_completed", "exercise_contribution_approved"],
  },
  firstPlanGenerated: { score: 9, actions: ["first_plan_ready"] },
  onboardingCompleted: { score: 9, actions: ["first_intake_completed"] },
  streakMilestone: { score: 9, actions: [] },
} as const satisfies Record<string, { score: number; actions: readonly XpAction[] }>;

const UNLOCK_ACTIONS: ReadonlySet<XpAction> = new Set(Object.values(UNLOCK_MOMENTS).flatMap((moment) => moment.actions));

/** Consecutive training days that count as a streak milestone. */
export const STREAK_MILESTONES = [7, 14, 30, 60, 100] as const;

export function earnsUnlock(actions: readonly XpAction[]): boolean {
  return actions.some((action) => UNLOCK_ACTIONS.has(action));
}

/** The streak milestone `next` just reached, if it crossed one since `previous`. */
export function streakMilestoneReached(previous: StreakValue, next: StreakValue): number | null {
  const reached = STREAK_MILESTONES.filter((days) => previous.current < days && next.current >= days);
  return reached.length ? reached[reached.length - 1] : null;
}
