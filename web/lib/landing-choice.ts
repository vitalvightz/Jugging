"use client";

import { useLayoutEffect } from "react";

import { writeStoredFlag } from "@/lib/history-hint";

/**
 * Which public landing a signed-out visitor last chose, kept on this device
 * only. unlxck.com opens on the coaches page unless the visitor last chose
 * the fighter page; anyone signed in goes to their own workspace instead.
 */
export const LANDING_CHOICE_KEY = "unlxck.landing";
export type LandingChoice = "coach" | "fighter";

/** Remembers the landing page being shown as the visitor's choice. */
export function useRememberLanding(choice: LandingChoice, remember = true): void {
  // Layout effect: stored before the page paints, so a quick tap away still counts.
  useLayoutEffect(() => {
    if (remember) writeStoredFlag(LANDING_CHOICE_KEY, choice);
  }, [choice, remember]);
}
