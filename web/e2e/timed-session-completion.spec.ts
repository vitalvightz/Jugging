import { expect, test, type Page } from "@playwright/test";
import type { StructuredBlock, StructuredSession, TodaySessionCompletionRequest } from "../lib/types";
import { createTimerState, endSession } from "../lib/session-timer/engine";
import { buildTimerItems } from "../lib/session-timer/plan";
import fixtures from "./fixtures/rehab-today.json";
import { isolateFromNetwork } from "./support";

const DAY = "2026-10-05";
const NOW = Date.parse(DAY + "T12:00:00Z");
const drill = { block_id: "drill", block_type: "mobility_activation", display_name: "Hip flow" };

async function openToday(page: Page, baseURL: string, options: {
  extra?: StructuredBlock;
  completed?: number[];
  failFirstSave?: boolean;
  existingChange?: boolean;
} = {}) {
  await isolateFromNetwork(page, baseURL);
  await page.clock.install({ time: NOW });
  await page.emulateMedia({ reducedMotion: "reduce" });
  const { profile, view } = structuredClone(fixtures.chest);
  const session = { session_id: "timer-test", title: "Movement session", session_type: "conditioning",
    blocks: options.extra ? [drill, options.extra] : [drill] } satisfies StructuredSession;
  const planId = view.active_plan.id;
  const runKey = `unlxck.session-timer.run:${planId}:${session.session_id}:${DAY}`;
  const authKey = `sb-${new URL(process.env.NEXT_PUBLIC_SUPABASE_URL ?? "https://stub.supabase.co").hostname.split(".")[0]}-auth-token`;
  Object.assign(view.active_plan, { phase: "GPP", fight_date: "2027-06-13" });
  Object.assign(view, { open_injuries: [], risk_watch: [],
    live_prescription: { revision: "a".repeat(64), frozen: false, safety_hold: false, changes: [], session } });
  Object.assign(view.today, { training_day: DAY, recommendation_state: "train_as_planned",
    decision_tier: "green", warnings: [], completion_status: options.completed ? "started" : "not_started",
    session_scope: "today", session_label: "Today's session",
    next_session: { ...session, calendar_date: DAY, session_relation: "today", effective_load: "low" } });
  const items = buildTimerItems([session]);
  const savedRun = options.completed ? {
    version: 2, key: runKey, itemIds: items.map(item => `${item.kind}:${item.id}`),
    state: endSession({ ...createTimerState(items), completed: options.completed, index: items.length - 1 }, NOW),
  } : null;
  await page.addInitScript(({ authKey, athleteId, runKey, savedRun }) => {
    localStorage.setItem(authKey, JSON.stringify({ access_token: "fixture", refresh_token: "fixture", token_type: "bearer",
      expires_at: Date.now() / 1000 + 86400, user: { id: athleteId, email: "fixture@example.com",
        aud: "authenticated", role: "authenticated", app_metadata: {}, user_metadata: {} } }));
    if (savedRun) localStorage.setItem(runKey, JSON.stringify(savedRun));
  }, { authKey, athleteId: profile.profile.athlete_id, runKey, savedRun });
  const writes: TodaySessionCompletionRequest[] = [];
  const batches: unknown[] = [];
  const award = { id: "session-award", action: "training_logged", amount: 25, awarded_at: new Date(NOW).toISOString() };
  const xpBaseline = page.waitForResponse(response => response.url().endsWith("/api/xp/progress"));
  const stored = options.existingChange ? [{ block_id: "drill", status: "modified", actual: {} }] : [];
  await page.route("**/api/**", async route => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    let body: unknown = {};
    if (path === "/api/me") body = profile;
    if (path === "/api/today") body = view;
    if (path === "/api/xp/progress") {
      const completed = view.today.completion_status === "done";
      const streak = completed ? 7 : 6;
      body = {
        state: { total_xp: completed ? 25 : 0, recent_awards: completed ? [award] : [], last_daily_login_date: null },
        streaks: { login: { current: 0, best: 0 }, adherence: { current: streak, best: streak } },
        opportunities: [], current_week: null, major_milestones: [],
      };
    }
    if (path === `/api/plans/${planId}`) body = { plan_id: planId, status: "ready", outputs: { structured_plan: {
      weeks: [{ week_index: 1, days: [{ date: DAY, sessions: [session] }] }],
    } } };
    if (/session-completions|sparring-logs|pending/.test(path)) body = { completions: [], logs: [], response_sets: [] };
    if (path === "/api/history/exercise-library") body = { exercises: [] };
    if (path === "/api/today/exercise-logs") {
      if (request.method() === "POST") {
        const batch = request.postDataJSON();
        batches.push(batch);
        for (const entry of batch.entries) {
          if (!stored.some(log => log.block_id === entry.block_id)) stored.push(entry);
        }
        body = { logs: stored };
      } else {
        // A log from another client can arrive after this page fetched its list.
        body = { logs: options.existingChange ? [] : stored, recent_loads: [], recent_performances: [] };
      }
    }
    if (path === "/api/today/session-completion" && request.method() === "POST") {
      const write = request.postDataJSON() as TodaySessionCompletionRequest;
      writes.push(write);
      if (write.status === "done" && options.failFirstSave && writes.filter(row => row.status === "done").length === 1) {
        return route.fulfill({ status: 500, json: { detail: "Session save failed" } });
      }
      Object.assign(view.today, { completion_status: write.status });
      body = { completion: { ...write, id: "completion" }, completion_status: write.status,
        session_xp_awards: write.status === "done" ? [award, award] : [] };
    }
    await route.fulfill({ json: body });
  });
  await page.goto(`/today?plan=${planId}`);
  await xpBaseline;
  return { writes, batches, runKey };
}

for (const failFirstSave of [false, true]) {
  test(failFirstSave ? "failed completion keeps the timer and retries once" : "Start session through timer to XP celebration", async ({ page, baseURL }) => {
    const { writes, batches, runKey } = await openToday(page, baseURL!, { failFirstSave });
    const timer = page.locator(".st-root");
    const celebration = page.getByRole("dialog", { name: "Session complete" });
    await page.getByRole("button", { name: "Start session", exact: true }).click();
    await timer.getByRole("button", { name: "Start", exact: true }).click();
    await timer.getByRole("button", { name: "Complete", exact: true }).click();
    if (failFirstSave) {
      await expect(timer.getByRole("alert")).toContainText("Your timer results are kept");
      expect(await page.evaluate(key => !!localStorage.getItem(key), runKey)).toBe(true);
      await expect(celebration).toHaveCount(0);
      await timer.getByRole("button", { name: "Retry save" }).evaluate(button => {
        button.dispatchEvent(new MouseEvent("click", { bubbles: true }));
        button.dispatchEvent(new MouseEvent("click", { bubbles: true }));
      });
    }
    await expect(celebration).toContainText("+25 XP");
    await expect(page.locator(".today-review-root, .st-root")).toHaveCount(0);
    expect(await page.evaluate(key => localStorage.getItem(key), runKey)).toBeNull();
    expect(batches).toEqual([{ plan_id: writes[0].plan_id, keep_existing: true,
      entries: [{ block_id: "drill", status: "as_prescribed" }] }]);
    expect(writes.map(row => row.status)).toEqual(failFirstSave ? ["started", "done", "done"] : ["started", "done"]);
    expect(writes.at(-1)).toMatchObject({ notes: "Timer: Hip flow: done", session_rpe: null, pain_after: null });
    await celebration.getByRole("button", { name: "Continue", exact: true }).click();
    await expect(celebration).toHaveCount(0);
    await expect(page.getByRole("region", { name: "Notifications" })).toContainText("7-day training streak");
    await expect(page.getByRole("button", { name: "Resume session" })).toHaveCount(0);
  });
}

const reviewCases = [
  { name: "incomplete timer", completed: [1, 0],
    extra: { block_id: "extra", block_type: "mobility_activation", display_name: "Shoulder flow" } },
  { name: "outstanding rehab decision", completed: [1, 1],
    extra: { block_id: "rehab", block_type: "rehab", display_name: "Rehab hold", sets: 1, reps: 6 } },
  { name: "sparring rounds", completed: [1, 1],
    extra: { block_id: "spar", block_type: "sparring", display_name: "Light sparring", rounds: 1,
      duration: { value: 3, unit: "minutes" } } },
  { name: "existing modified exercise log", completed: [1], existingChange: true },
] satisfies ({ name: string } & NonNullable<Parameters<typeof openToday>[2]>)[];

for (const scenario of reviewCases) {
  test(`${scenario.name} still opens session review`, async ({ page, baseURL }) => {
    const { writes, batches } = await openToday(page, baseURL!, scenario);
    const review = page.locator(".today-review-root");
    await expect(review).toBeVisible();
    if (scenario.name === "incomplete timer") {
      await review.getByText("Add notes", { exact: true }).click();
      await expect(review.getByRole("textbox", { name: "Session Notes (optional)" })).toHaveValue("Timer: Hip flow: done");
    }
    if (scenario.extra?.block_type === "rehab") await expect(review.getByRole("group", { name: "Did you complete your rehab?" })).toBeVisible();
    if (scenario.extra?.block_type === "sparring") await expect(page.getByRole("dialog", { name: "Log your sparring" })).toBeVisible();
    if (scenario.existingChange) {
      expect(batches).toHaveLength(1);
      await expect(review.locator(".today-review-outcome")).toHaveText("Save as modified");
    }
    expect(writes).toHaveLength(0);
  });
}
