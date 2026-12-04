// The private trial briefing shown once between account creation and
// onboarding, and kept permanently readable in Settings.
//
// Testers were completing onboarding without ever being told what the trial
// asks of them, so the copy lives here as data: one source for the gate screen
// and the Settings guide, and it stays unit-testable without a DOM.

import type { MeResponse } from "@/lib/types";

export const PRIVATE_TRIAL_TITLE = "UNLXCK PRIVATE TRIAL";

export const PRIVATE_TRIAL_INTRO =
  "You have early access to UNLXCK. Integrate the platform into your daily routine to manage training, preparation and performance.";

export const PRIVATE_TRIAL_DUTIES: readonly string[] = [
  "Complete your profile and onboarding.",
  "Manage your training, log sessions and technical work, and complete daily check-ins.",
  "Monitor your recovery, readiness and progress. Explore the features relevant to your routine.",
  "Record footage of yourself genuinely using UNLXCK.",
  "Submit an honest video testimonial and constructive written feedback.",
  "Report bugs with screenshots where possible.",
];

export const PRIVATE_TRIAL_CHECKS: readonly string[] = [
  "Does UNLXCK improve how you manage your training?",
  "Does it help you understand your performance?",
  "Are the features intuitive and useful?",
  "What could improve your experience?",
  "What is missing from your routine?",
];

export const PRIVATE_TRIAL_CLOSING =
  "Complete your commitments within 14 days to earn continued complimentary beta access and three months of free premium access upon public launch. Some features may still have issues; your feedback helps shape UNLXCK.";

export const PRIVATE_TRIAL_ACKNOWLEDGE_LABEL = "I UNDERSTAND AND CONTINUE";

/**
 * True while the athlete still owes an acknowledgement.
 *
 * Only athletes are gated: admins, coaches and gym owners land on their own
 * workspaces and never pass through athlete onboarding. An unresolved profile
 * is never gated either — the auth guard handles that case, and blocking on a
 * null profile would strand the loading state behind this screen.
 */
export function requiresPrivateTrialAcknowledgement(me: MeResponse | null): boolean {
  if (!me || me.profile.role !== "athlete") {
    return false;
  }
  return !me.profile.private_trial_ack_at;
}
