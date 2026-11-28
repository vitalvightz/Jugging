import assert from "node:assert/strict";
import test from "node:test";

import { STREAK_MILESTONES, UNLOCK_MOMENTS, earnsUnlock, streakMilestoneReached } from "./unlock-moments";

const streak = (current: number) => ({ current, best: current, lastDate: null });

test("the five unlock moments carry their priority scores", () => {
  assert.deepEqual(
    Object.fromEntries(Object.entries(UNLOCK_MOMENTS).map(([name, moment]) => [name, moment.score])),
    { sessionCompleted: 10, badgeEarned: 10, firstPlanGenerated: 9, streakMilestone: 9, onboardingCompleted: 9 },
  );
});

test("sessions, milestone badges, first plan and onboarding unlock; routine actions do not", () => {
  for (const action of ["planned_session_completed", "training_logged", "training_days_10", "camp_completed", "first_plan_ready", "first_intake_completed"] as const) {
    assert.equal(earnsUnlock([action]), true, action);
  }
  for (const action of ["daily_login", "readiness_checkin_completed", "injury_update_completed", "feedback_submitted"] as const) {
    assert.equal(earnsUnlock([action]), false, action);
  }
  assert.equal(earnsUnlock(["daily_login", "training_logged"]), true);
});

test("a streak milestone fires once, on the day it is crossed", () => {
  assert.deepEqual(STREAK_MILESTONES, [7, 14, 30, 60, 100]);
  assert.equal(streakMilestoneReached(streak(6), streak(7)), 7);
  assert.equal(streakMilestoneReached(streak(7), streak(8)), null);
  assert.equal(streakMilestoneReached(streak(29), streak(30)), 30);
  assert.equal(streakMilestoneReached(streak(10), streak(0)), null);
  assert.equal(streakMilestoneReached(streak(0), streak(15)), 14);
});
