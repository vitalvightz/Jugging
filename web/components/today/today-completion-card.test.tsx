import "../test-dom";

import test from "node:test";
import assert from "node:assert/strict";
import { renderToStaticMarkup } from "react-dom/server";

import { XpContext } from "../xp-provider";
import { createFreshXpProgress } from "../../lib/xp-progress";
import { TodayCompletionCard } from "./today-completion-card";

function render(withXp: boolean) {
  const progress = createFreshXpProgress();
  progress.state.totalXp = 140;
  progress.state.recentAwards = [
    { id: "a1", action: "planned_session_completed", amount: 50, awardedAt: "2026-11-28T10:00:00Z", calendarDate: "2026-11-28" },
    { id: "a2", action: "readiness_checkin_completed", amount: 10, awardedAt: "2026-11-28T07:00:00Z", calendarDate: "2026-11-28" },
    { id: "a3", action: "training_logged", amount: 25, awardedAt: "2026-11-28T08:00:00Z", calendarDate: "2026-11-28" },
    { id: "a4", action: "planned_session_completed", amount: 50, awardedAt: "2026-11-27T10:00:00Z", calendarDate: "2026-11-27" },
  ];
  progress.currentWeek = { planId: "p", weekId: "w", weekIndex: 0, phaseLabel: "GPP", startDate: "2026-11-23",
    endDate: "2026-11-29", completedSessions: 3, plannedSessions: 4, remainingSessions: 1, complete: false, weekXpEarned: false };
  const card = <TodayCompletionCard trainingDay="2026-11-28" sessionTitle="Conditioning" />;
  return renderToStaticMarkup(withXp ? (
    <XpContext.Provider value={{ progress, isHydrated: true, isRefreshing: false, error: null, feedback: null,
      refresh: async () => {}, dismissFeedback: () => {} }}>{card}</XpContext.Provider>
  ) : card);
}

test("a logged session shows what was done and what it earned today", () => {
  const html = render(true);
  assert.match(html, /Session complete/);
  assert.match(html, /Conditioning/);
  // Only today's planned-session award belongs on the completion card.
  assert.match(html, /\+50 XP/);
  assert.match(html, /3 of 4 sessions/);
  assert.match(html, /role="progressbar"/);
});

test("without XP data the accomplishment still shows, with no invented numbers", () => {
  const html = render(false);
  assert.match(html, /Session complete/);
  assert.doesNotMatch(html, /XP|sessions|progressbar/);
});
