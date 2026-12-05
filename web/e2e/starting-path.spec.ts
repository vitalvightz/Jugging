import { expect, test, type Page } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import { isolateFromNetwork } from "./support";
import type { TrainingHistorySession } from "../lib/training-history";

const longWatch = {
  objective: "Advance behind a shape that protects against the known return.",
  instructions: [
    "Identify the expected opponent's highest-value counter against forward movement.",
    "Locate the earliest body cue and the range where that counter becomes live.",
    "Build the pressure action that closes space while covering or removing its line.",
  ],
  title: "Pressure Without Counter Exposure (Kickboxing)",
  insight: "Use the first exchanges to gather specific information instead of trying to solve the entire matchup immediately.",
};

const fightIQ = {
  title: "The scoring edge",
  insight: "Where should you look to reset after scoring?",
  fight_iq: {
    key: "boxing.distance_striker.001",
    options: ["Far out of range", "At the edge of your jab range", "Where both jabs can land"],
    correct_index: 1,
    explanation: "You have a useful reach advantage at that distance.",
    takeaway: "Keep a scoring threat without giving up your range.",
  },
};

async function setup(page: Page, baseURL: string, options: { path?: string | null; failSave?: boolean; failMe?: boolean; failToday?: boolean; terms?: boolean; plan?: boolean; consent?: boolean; rejectConsent?: boolean; failConsent?: boolean; manualHistory?: TrainingHistorySession[]; sharedHistory?: TrainingHistorySession[]; activePlan?: boolean; scheduledSession?: "today" | "next"; dailyWatch?: boolean; fightIQ?: boolean; recoveryDay?: boolean; legacyWatch?: boolean; appearance?: "light" | "dark"; sports?: string[]; loggedSession?: boolean; startableSession?: boolean; startedSession?: boolean; trainingDay?: string } = {}) {
  await isolateFromNetwork(page, baseURL);
  const storageKey = `sb-${new URL(process.env.NEXT_PUBLIC_SUPABASE_URL ?? "https://stub.supabase.co").hostname.split(".")[0]}-auth-token`;
  await page.addInitScript(([key, value]) => localStorage.setItem(key, value), [storageKey, JSON.stringify({
    access_token: "tracking-test-token", refresh_token: "test-refresh", token_type: "bearer",
    expires_in: 86400, expires_at: Math.floor(Date.now() / 1000) + 86400,
    user: { id: "athlete-1", email: "fighter@example.com", aud: "authenticated", role: "authenticated", app_metadata: {}, user_metadata: {} },
  })]);
  const trainingDay = options.trainingDay ?? "2026-10-18";
  let path = options.path ?? null;
  let sports = options.sports ?? ["boxing"];
  let healthConsent = options.consent !== false;
  let consentFailed = false;
  let failed = false;
  let sessions: Record<string, unknown>[] = options.sharedHistory ?? [];
  let manualSessions: Record<string, unknown>[] = options.manualHistory ?? [];
  const writes: Record<string, unknown>[] = [];
  let injuries: Record<string, unknown>[] = [];
  const sparringLogs: Record<string, unknown>[] = [];
  let checkin: Record<string, unknown> | null = null;
  await page.route("**/api/**", async route => {
    const request = route.request();
    const endpoint = new URL(request.url()).pathname;
    const json = (body: unknown, status = 200) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
    if (endpoint === "/api/me" || endpoint === "/api/me/compliance") {
      if (options.failMe) return json({ detail: "Unavailable" }, 503);
      if (endpoint === "/api/me/compliance") {
        writes.push(request.postDataJSON());
        if (options.failConsent && !consentFailed) { consentFailed = true; return json({ detail: "Unavailable" }, 503); }
        healthConsent = request.postDataJSON().health_data_consent === true;
      }
      if (request.method() === "PUT") {
        const body = request.postDataJSON(); writes.push(body);
        if (options.failSave && !failed) { failed = true; return json({ detail: "Unavailable" }, 503); }
        path = body.starting_path;
        if (body.technical_style) sports = body.technical_style;
      }
      return json({ profile: { starting_path: path, athlete_id: "athlete-1", email: "fighter@example.com", full_name: "Alex", role: "athlete", access_status: "approved",
        technical_style: sports, tactical_style: [], stance: "orthodox", professional_status: "amateur", record: "",
        athlete_timezone: "Europe/London", athlete_locale: "en", appearance_mode: options.appearance ?? "dark", nutrition_profile: {},
        date_of_birth: "1995-01-01", meets_minimum_age: true, is_minor: false, terms_accepted: options.terms !== false, health_consent_granted: healthConsent,
        training_habits: options.manualHistory ? { enabled: true, decisions: [] } : undefined,
      }, plan_count: options.plan ? 1 : 0, latest_plan: options.plan ? { plan_id: "plan-9", status: "ready" } : null, latest_intake: null, username_rate_limit: {} });
    }
    if (endpoint === "/api/today") return options.failToday ? json({ detail: "Unavailable" }, 503) : json({
      active_plan: options.activePlan ? { id: "plan-9", name: "Autumn camp", phase: "GPP", fight_date: "2026-12-12" } : {},
      today: { training_day: trainingDay, warnings: [], next_session: {}, completion_status: options.loggedSession ? "done" : options.startedSession ? "started" : "not_started", session_scope: "none",
        ...(options.dailyWatch ? { daily_watch_unlocked: Boolean(checkin), daily_watch: options.fightIQ ? fightIQ : options.legacyWatch ? { title: longWatch.title, insight: longWatch.insight } : { ...longWatch, is_recovery_day: options.recoveryDay } } : {}),
        ...(options.scheduledSession ? { next_session: { title: "Hard sparring", session_relation: options.scheduledSession, ...(options.startableSession ? { session_id: "sparring-1" } : {}) }, session_scope: options.scheduledSession } : {}),
        ...(checkin ? { recommendation_state: checkin.recommendation_state, decision_tier: checkin.decision_tier, recommendation_reason: checkin.recommendation_reason }
          : { recommendation_state: "not_checked_in", decision_tier: "not_checked_in" }) },
      open_injuries: injuries, risk_watch: [], week_summary: {}, quick_actions: [],
      ...(sparringLogs.some(log => log.rocked) ? { today: { training_day: "2026-10-18", recommendation_state: "not_checked_in", decision_tier: "not_checked_in", warnings: [], next_session: {}, completion_status: "not_started", session_scope: "none",
        primary_safety_notice: { code: "head_impact_no_contact", injury_id: "", chip: "CHECK", title: "No more contact today", action: "You reported being rocked or dropped. No more contact today, and tell your coach.", detail: "Get checked if symptoms appear.", tone: "red" } } } : {}),
    });
    if (endpoint === "/api/today/checkin" && request.method() === "POST") {
      const body = request.postDataJSON(); writes.push(body);
      const pulled = body.pain === "high";
      const reason = pulled
        ? "Rehab only today.\nPain is high, so contact and impact are not safe today.\nUse rehab or easy mobility only; skip sparring, pads, bag work, and conditioning."
        : "No warning signs today.\nYour sleep, body, and pain checks are all clear today.\nTrain as your coach plans and stop anything that hurts.";
      checkin = { recommendation_state: pulled ? "pull_back" : "train_as_planned", decision_tier: pulled ? "pull_back" : "green", recommendation_reason: reason };
      return json({ checkin: { ...body, id: "checkin-1", athlete_id: "athlete-1", plan_id: null, phase: null, training_day: trainingDay, ...checkin },
        training_day: trainingDay, recommendation_state: checkin.recommendation_state, recommendation_reason: reason, triggers: [], warnings: [] }, 201);
    }
    if (endpoint === "/api/today/sparring-log" && request.method() === "POST") {
      const body = request.postDataJSON(); writes.push(body);
      const replay = sparringLogs.find(log => log.client_request_id === body.client_request_id);
      const log = replay ?? { ...body, id: `spar-${sparringLogs.length}`, athlete_id: "athlete-1", training_day: "2026-10-18", created_at: "" };
      if (!replay) sparringLogs.push(log);
      return json({ log, review_created: Boolean(log.rocked), safety_notice: log.rocked ? "You logged being rocked or dropped. No more contact today." : null }, 201);
    }
    if (endpoint === "/api/today/injury-checkin" && request.method() === "POST") {
      const body = request.postDataJSON(); writes.push(body);
      if (!healthConsent) return json({ detail: { code: "health_data_consent_required", message: "Health-data consent is required." } }, 403);
      for (const item of body.injuries as Record<string, unknown>[]) {
        if (!item.flag_id) injuries = [...injuries, { id: `flag-${injuries.length + 1}`, athlete_id: "athlete-1", source: "checkin", plan_id: null,
          body_area: item.body_area, description: item.description, severity: item.severity, status: "open", latest_reported_status: "ongoing",
          surface_class: "non_surface", created_at: "2026-10-18T09:00:00Z", updated_at: "2026-10-18T09:00:00Z" }];
        else if (item.status === "resolved") injuries = injuries.filter(row => row.id !== item.flag_id);
        else injuries = injuries.map(row => row.id === item.flag_id ? { ...row, latest_reported_status: item.status } : row);
      }
      return json({ open_injuries: injuries }, 201);
    }
    if (endpoint === "/api/training/history") return json({ sessions: new URL(request.url()).searchParams.get("manual_only") === "true" ? manualSessions : sessions });
    if (endpoint === "/api/training/sessions" && request.method() === "POST") {
      const body = request.postDataJSON(); writes.push(body);
      if (!healthConsent || options.rejectConsent) return json({ detail: { code: "health_data_consent_required", message: "Health-data consent is required." } }, 403);
      const row = { ...body, id: `manual-${sessions.length}`, source: "external", training_day: "2026-10-18", title: body.activity === "sparring" ? "Sparring" : "Boxing", status: "done", plan_id: null };
      sessions = [row, ...sessions]; manualSessions = [row, ...manualSessions]; return json(row, 201);
    }
    if (endpoint === "/api/plans/active") return json({ detail: "No active plan" }, 404);
    if (endpoint === "/api/plans") return json([]);
    return json({ notifications: [], unread_count: 0, level: 1, total_xp: 0 });
  });
  return writes;
}

test("Home opens the scheduled session check-in in one tap on mobile", async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await setup(page, baseURL!, { activePlan: true, plan: true, scheduledSession: "next" });
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Hard sparring", level: 1 })).toBeInViewport();
  const action = page.getByRole("link", { name: "Check in now", exact: true });
  await expect(action).toBeInViewport();
  await page.screenshot({ animations: "disabled", path: test.info().outputPath("athlete-home.png") });
  await action.click();
  const form = page.locator("#today-checkin");
  // One tap lands on the check-in card with its questions in view.
  await expect(page.locator("[data-verdict]")).toContainText("Check-in due");
  await expect(page.locator("[data-verdict]")).toBeInViewport();
  await expect(form.getByRole("group", { name: "Sleep" })).toBeInViewport({ ratio: 1 });
  await page.screenshot({ animations: "disabled", path: test.info().outputPath("today-checkin.png") });
  await form.getByRole("button", { name: "Submit check-in" }).click();
  await expect(form).toHaveCount(0);
  await page.goto("/");
  await expect(page.getByRole("link", { name: "Preview session" })).toBeVisible();
});

test("Home labels the check-in for a session scheduled today", async ({ page, baseURL }) => {
  await setup(page, baseURL!, { activePlan: true, plan: true, scheduledSession: "today" });
  await page.goto("/");
  await expect(page.getByRole("link", { name: "Check in for this session", exact: true })).toHaveAttribute("href", "/today#today-checkin");
});

test("Home keeps a daily check-in when an active plan has no scheduled session", async ({ page, baseURL }) => {
  await setup(page, baseURL!, { activePlan: true, plan: true });
  await page.goto("/");
  await page.getByRole("link", { name: "Check in now" }).click();
  const form = page.locator("#today-checkin");
  await expect(page.locator("[data-verdict]")).toBeInViewport();
  await expect(form.getByRole("group", { name: "Sleep" })).toBeInViewport();
});

test("tracking keeps consent optional and grants it in one explicit tap inside the logger", async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const writes = await setup(page, baseURL!, { consent: false });
  await page.goto("/get-started");
  await page.getByRole("button", { name: /Track my training/ }).click();
  // Tracking athletes land on Home; logging lives on Today.
  await expect(page).toHaveURL(/\/$/);
  await page.goto("/today");
  await page.getByRole("button", { name: "Log session", exact: true }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toContainText("Training logs include health information, like effort and sparring.");
  await expect(dialog.getByRole("form")).toHaveCount(0);
  const allow = dialog.getByRole("button", { name: "Allow health-data use and continue", exact: true });
  await expect(allow).toBeFocused();
  expect(writes).toEqual([{ starting_path: "tracking_first" }]);
  expect((await new AxeBuilder({ page }).include("dialog").analyze()).violations).toEqual([]);
  await page.screenshot({ path: test.info().outputPath("contextual-consent.png") });
  await allow.click();
  await expect(page).toHaveURL(/\/today$/);
  await expect(page.getByRole("form", { name: "Log session", exact: true })).toBeVisible();
  // The athlete boxes, so the first Activity choice is a boxing session type.
  await expect(page.getByRole("button", { name: "Pads", exact: true })).toBeFocused();
  expect(writes).toEqual([{ starting_path: "tracking_first" }, { health_data_consent: true }]);
});

test("declining contextual consent keeps tracking and the round timer available", async ({ page, baseURL }) => {
  const writes = await setup(page, baseURL!, { consent: false, path: "tracking_first" });
  await page.goto("/today");
  await page.getByRole("button", { name: "Log session", exact: true }).click();
  await page.getByRole("button", { name: "Not now", exact: true }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(page.getByRole("link", { name: /^Round timer/ })).toHaveAttribute("href", "/timer");
  expect(writes).toEqual([]);
});

test("failed contextual consent remains optional and can be retried", async ({ page, baseURL }) => {
  const writes = await setup(page, baseURL!, { consent: false, path: "tracking_first", failConsent: true });
  await page.goto("/today");
  await page.getByRole("button", { name: "Log session", exact: true }).click();
  const allow = page.getByRole("button", { name: "Allow health-data use and continue", exact: true });
  await allow.click();
  await expect(page.getByRole("dialog").getByRole("alert")).toContainText("could not be saved");
  await expect(page.getByRole("form", { name: "Log session", exact: true })).toHaveCount(0);
  await allow.click();
  await expect(page.getByRole("form", { name: "Log session", exact: true })).toBeVisible();
  expect(writes).toEqual([{ health_data_consent: true }, { health_data_consent: true }]);
});

test("server-side consent withdrawal replaces the logger with a recovery route", async ({ page, baseURL }) => {
  await setup(page, baseURL!, { path: "tracking_first", rejectConsent: true });
  await page.goto("/today");
  await page.getByRole("button", { name: "Log session", exact: true }).click();
  const form = page.getByRole("form", { name: "Log session", exact: true });
  await form.getByRole("button", { name: "Pads", exact: true }).click();
  await form.getByRole("button", { name: "45", exact: true }).click();
  await form.getByRole("button", { name: "Moderate", exact: true }).click();
  await form.getByRole("button", { name: "Save Session", exact: true }).click();
  await expect(page.getByRole("dialog").getByRole("button", { name: "Allow health-data use and continue", exact: true })).toBeVisible();
  await expect(form).toHaveCount(0);
});

for (const failedSource of ["none", "manual", "shared"]) {
  test(`habits use manual-only evidence independently of shared history (${failedSource})`, async ({ page, baseURL }) => {
    await page.clock.setFixedTime(new Date("2026-10-18T12:00:00Z"));
    const manual: TrainingHistorySession[] = ["2026-10-11", "2026-10-04"].map(day => ({
      id: day, source: "external", training_day: day, status: "done", title: "Boxing", activity: "boxing", duration_minutes: 45, effort: "moderate", plan_id: null,
    }));
    const prescribed: TrainingHistorySession[] = Array.from({ length: 30 }, (_, index) => ({
      id: `plan-${index}`, source: "unlxck", training_day: "2026-10-18", status: "done", title: "Prescribed strength", activity: null, duration_minutes: null, effort: null, plan_id: "old-plan",
    }));
    await setup(page, baseURL!, { path: "tracking_first", manualHistory: manual, sharedHistory: prescribed });
    const urls: string[] = [];
    page.on("request", request => { if (request.url().includes("/api/training/history")) urls.push(request.url()); });
    if (failedSource !== "none") await page.route(failedSource === "manual" ? "**/api/training/history?manual_only=true&limit=200" : "**/api/training/history", route => route.fulfill({ status: 503, contentType: "application/json", body: '{}' }));
    await page.goto("/today");
    await expect.poll(() => urls.some(url => url.endsWith("manual_only=true&limit=200"))).toBe(true);
    if (failedSource === "manual") await expect(page.getByText("Boxing every Sunday?", { exact: true })).toHaveCount(0);
    else await expect(page.getByText("Boxing every Sunday?", { exact: true })).toBeVisible();
    // Today carries no recent-history list or habit settings; History owns the record.
    await expect(page.getByRole("region", { name: "Training history", exact: true })).toHaveCount(0);
    await expect(page.getByText("Training habits", { exact: true })).toHaveCount(0);
  });
}

for (const width of [320, 390, 1280]) {
  test(`Tracking choice, log, repeat and plan later (${width}px)`, async ({ page, baseURL }) => {
    await page.setViewportSize({ width, height: 844 });
    const errors: string[] = []; page.on("pageerror", e => errors.push(e.message));
    const writes = await setup(page, baseURL!);
    await page.goto("/get-started");
    await expect(page.getByRole("heading", { name: "How would you like to start?" })).toBeVisible();
    await expect(page.getByText("Choose your sport and how you want to train.")).toBeVisible();
    await expect(page.getByRole("button", { name: "Open navigation" })).toHaveCount(0);
    await expect(page.locator(".app-sidebar, .mobile-tab-bar")).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Sign out", exact: true })).toBeVisible();
    const choices = page.locator('[aria-busy="false"] > button');
    const sizes = await choices.evaluateAll(elements => elements.map(element => element.getBoundingClientRect().height));
    expect(sizes).toHaveLength(2);
    // Building an S&C plan is offered first.
    await expect(choices.first()).toContainText("Generate my S&C plan");
    await expect(choices.first()).toContainText("Build a personalised plan around your sport, schedule and goals.");
    await expect(choices.nth(1)).toContainText("Already have a coach or programme? Log training, sparring and recovery.");
    // Slim list rows, not cards: touch-sized, but no taller than a short two-line row.
    expect(sizes.every(size => size >= 44 && size <= 96)).toBe(true);
    await page.screenshot({ path: test.info().outputPath(`choice-${width}.png`) });
    const tracking = page.getByRole("button", { name: /Track my training/ });
    await tracking.focus(); await expect(tracking).toBeFocused();
    expect(await tracking.evaluate(element => getComputedStyle(element).boxShadow)).toBe("none");
    expect((await new AxeBuilder({ page }).include("main").analyze()).violations).toEqual([]);
    await page.screenshot({ path: test.info().outputPath(`choice-focus-${width}.png`) });
    await tracking.press("Enter");
    // Tracking athletes land on Home; logging lives on Today.
    await expect(page).toHaveURL(/\/$/);
    await expect(page.getByRole("link", { name: "Add my plan" })).toHaveAttribute("href", "/plans/custom");
    await page.goto("/today");
    await expect(page.locator("html")).toHaveAttribute("data-app-surface", "workspace");
    await expect(page.getByRole("button", { name: "Repeat last session", exact: true })).toHaveCount(0);
    const quickActions = page.getByRole("navigation", { name: "Quick actions" });
    // Phones hide Quick actions: the tab bar and + Create carry them.
    if (width <= 720) await expect(quickActions).toBeHidden();
    else {
      await expect(quickActions.getByRole("link", { name: "Round timer" })).toHaveCount(0);
      await expect(quickActions.getByRole("link", { name: "Generate my S&C plan" })).toBeVisible();
      await expect(quickActions.getByRole("link", { name: "Add my plan" })).toHaveAttribute("href", "/plans/custom");
    }
    // The daily check-in is the same as a planned athlete's, sent plan-free.
    // The check-in leads: its questions sit inside the verdict card, no tiles.
    await expect(page.locator("[data-verdict]")).toContainText("Check-in due");
    await expect(page.getByRole("list", { name: "Today command status" })).toHaveCount(0);
    await expect(page.locator("#today-checkin.today-checkin-embedded")).toBeVisible();
    await page.getByRole("button", { name: "Log session", exact: true }).click();
    const form = page.getByRole("form", { name: "Log session", exact: true });
    // A boxer's Activity choices are boxing session types.
    await form.getByRole("button", { name: "Pads", exact: true }).click();
    await form.getByRole("button", { name: "45", exact: true }).click();
    await form.getByRole("button", { name: "Moderate", exact: true }).click();
    await form.getByRole("button", { name: "Save Session", exact: true }).click();
    await expect(page.getByRole("dialog")).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Log session", exact: true })).toBeFocused();
    await expect(page.getByRole("button", { name: "Repeat last session", exact: true })).toBeVisible();
    await expect(page.getByRole("button", { name: "Repeat last session", exact: true })).toContainText("Boxing · Pads");
    // Boxing gets no sparring follow-up; the tile now reports today's log.
    await expect(page.getByRole("dialog", { name: "Log your sparring" })).toHaveCount(0);
    await expect(page.locator("[data-verdict]")).toContainText("Check-in due");
    await page.reload();
    // Still not checked in, so after reload the verdict leads with the check-in.
    await expect(page.locator("[data-verdict]")).toContainText("Check-in due");
    await expect(page.getByRole("button", { name: "Repeat last session", exact: true })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    expect((await new AxeBuilder({ page }).include("main").analyze()).violations).toEqual([]);
    await page.screenshot({ path: test.info().outputPath(`tracking-${width}.png`) });
    // Home keeps its layout, filled from what was logged; no redirect to Today.
    await page.goto("/");
    await expect(page).toHaveURL(/\/$/);
    await expect(page.locator("html")).toHaveAttribute("data-app-surface", "workspace");
    // Not checked in yet, so the check-in leads; the logged session fills the strip and summary.
    await expect(page.getByRole("heading", { name: "How are you today?", level: 1 })).toBeVisible();
    await expect(page.getByLabel("Training status")).toContainText("1 session");
    await expect(page.getByRole("region", { name: "Training summary" })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    // Measure settled colours after the brand-to-workspace transition. Keep
    // every contrast check; an in-flight fade is not the final reading state.
    await page.evaluate(async () => {
      await Promise.all(document.getAnimations()
        .filter(animation => animation.effect && animation.effect.getTiming().iterations !== Infinity)
        .map(animation => animation.finished.catch(() => {})));
    });
    expect((await new AxeBuilder({ page }).include("main").analyze()).violations).toEqual([]);
    await page.screenshot({ path: test.info().outputPath(`tracking-home-${width}.png`) });
    await page.getByRole("link", { name: "Generate my S&C plan" }).first().click();
    await expect(page).toHaveURL(/\/quick-build$/);
    expect(writes[0]).toEqual({ starting_path: "tracking_first" });
    expect(writes[1]).toMatchObject({ activity: "boxing", duration_minutes: 45, effort: "moderate" });
    expect(writes[1]).not.toHaveProperty("plan_id");
    expect(errors).toEqual([]);
  });
}

test("Saving failure stays on choice and retry saves plan-first", async ({ page, baseURL }) => {
  const writes = await setup(page, baseURL!, { failSave: true });
  await page.goto("/get-started");
  const plan = page.getByRole("button", { name: /Generate my S&C plan/ });
  await plan.click(); await expect(page.getByRole("alert").filter({ hasText: "could not be saved" })).toBeVisible();
  await expect(page).toHaveURL(/\/get-started$/); await expect(plan).toBeEnabled();
  await plan.click(); await expect(page).toHaveURL(/\/quick-build$/);
  expect(writes).toEqual([{ starting_path: "plan_first" }, { starting_path: "plan_first" }]);
});

test("focused entry keeps sign-out available without choosing a path", async ({ page, baseURL }) => {
  const writes = await setup(page, baseURL!);
  await page.route("**/auth/v1/logout**", route => route.fulfill({ status: 204 }));
  await page.goto("/get-started");
  await page.getByRole("button", { name: "Sign out", exact: true }).click();
  await expect(page).toHaveURL(/\/login$/);
  expect(writes).toEqual([]);
});

test("Unaccepted terms precede the choice", async ({ page, baseURL }) => {
  await setup(page, baseURL!, { terms: false }); await page.goto("/get-started");
  await expect(page).toHaveURL(/\/consent$/);
  await expect(page.getByRole("button", { name: /Track my training/ })).toHaveCount(0);
});

test("Existing athlete with a plan lands on Today", async ({ page, baseURL }) => {
  await setup(page, baseURL!, { path: "tracking_first", plan: true }); await page.goto("/get-started");
  await expect(page).toHaveURL(/\/today$/);
});

test("Profile failure never becomes first-use onboarding", async ({ page, baseURL }) => {
  await setup(page, baseURL!, { failMe: true }); await page.goto("/get-started");
  await expect(page.getByRole("heading", { name: "Couldn’t load your account" })).toBeVisible();
  await expect(page.getByRole("button", { name: /Track my training/ })).toHaveCount(0);
});

test("Today failure never becomes a no-plan empty state", async ({ page, baseURL }) => {
  await setup(page, baseURL!, { path: "tracking_first", failToday: true }); await page.goto("/today");
  await expect(page.getByRole("heading", { name: "Today didn’t load" })).toBeVisible();
  await expect(page.getByText("No training logged yet", { exact: true })).toHaveCount(0);
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Today didn’t load" })).toBeVisible();
  await expect(page.getByText("Build your fight camp in minutes.", { exact: true })).toHaveCount(0);
});

for (const width of [320, 390, 1280]) {
  test(`no-plan athlete reports, updates and resolves an injury on the shared Today (${width}px)`, async ({ page, baseURL }) => {
    await page.setViewportSize({ width, height: 844 });
    const writes = await setup(page, baseURL!, { path: "tracking_first" });
    await page.goto("/today");
    const manager = page.locator("#today-injury");
    await expect(manager).toContainText("Nothing flagged right now.");
    // Compact by default: the questionnaire stays closed until asked for.
    await expect(manager.locator("form.today-injury-add")).toBeHidden();
    await manager.getByRole("button", { name: /Report pain or injury/ }).click();
    const add = page.getByRole("dialog", { name: "Add injury", exact: true });
    await add.getByRole("button", { name: /Enter it manually/ }).click();
    await add.getByLabel(/Affected area/).fill("left shoulder");
    await add.getByLabel(/Affected area/).press("Tab");
    await add.getByRole("button", { name: "Soreness", exact: true }).click();
    await add.getByRole("slider", { name: "Impact on training", exact: true }).focus();
    await page.keyboard.press("Home");
    await add.getByRole("button", { name: "Save injury", exact: true }).click();
    await expect(add).toHaveCount(0);
    // The injury card carries it; Today has no separate status tiles.
    await expect(manager).toContainText(/left shoulder/i);
    expect(writes[0]).toMatchObject({ injuries: [{ body_area: "left shoulder" }] });
    expect(writes[0]).not.toHaveProperty("plan_id");
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    expect((await new AxeBuilder({ page }).include("main").analyze()).violations).toEqual([]);
    await page.screenshot({ path: test.info().outputPath(`no-plan-injury-${width}.png`), fullPage: true });

    await manager.locator(".today-injury-summary-row").click();
    const details = page.getByRole("dialog", { name: "Injury details" });
    await details.getByRole("button", { name: "Better", exact: true }).click();
    await expect.poll(() => writes.length).toBe(2);
    expect(writes[1]).toEqual({ injuries: [{ flag_id: "flag-1", status: "improving" }] });
    await details.getByRole("button", { name: "Mark resolved" }).click();
    await page.getByRole("alertdialog").getByRole("button", { name: "Yes, resolve", exact: true }).click();
    await expect(manager).toContainText("Nothing flagged right now.");
    expect(writes[2]).toEqual({ injuries: [{ flag_id: "flag-1", status: "resolved" }] });
    // Injury resolved and check-in still due: the tiles fold away again.
    await expect(page.getByRole("list", { name: "Today command status" })).toHaveCount(0);
  });
}

test("without health-data consent the injury form is never offered", async ({ page, baseURL }) => {
  const writes = await setup(page, baseURL!, { path: "tracking_first", consent: false });
  await page.goto("/today");
  const injuries = page.locator("#today-injury");
  await expect(injuries).toContainText("Reporting an injury needs health-data consent.");
  await expect(injuries.getByRole("button", { name: /Add injury|Report pain or injury/ })).toHaveCount(0);
  expect(writes).toEqual([]);
});

for (const width of [320, 390, 1280]) {
  test(`a tracking athlete with an active plan keeps the same Today with prescribed content (${width}px)`, async ({ page, baseURL }) => {
    await page.setViewportSize({ width, height: 844 });
    await setup(page, baseURL!, { path: "tracking_first", activePlan: true, plan: true });
    await page.goto("/today");
    await expect(page.getByRole("heading", { name: "Today", level: 1 })).toHaveCount(1);
    // Before the check-in the verdict asks for it; the camp name returns once checked in.
    await expect(page.locator("[data-verdict]")).toContainText("Check-in due");
    await expect(page.getByRole("list", { name: "Today command status" })).toHaveCount(0);
    await expect(page.locator("#today-checkin.today-checkin-embedded")).toBeVisible();
    // With a plan, quick actions would only repeat the navigation.
    await expect(page.getByRole("navigation", { name: "Quick actions" })).toHaveCount(0);
    // Shared sections are the same components as the no-plan state.
    await expect(page.locator("#today-injury")).toContainText("Nothing flagged right now.");
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await page.screenshot({ path: test.info().outputPath(`planned-today-${width}.png`), fullPage: true });
  });
}

async function logSparring(page: Page, effort: "Easy" | "Moderate" | "Hard") {
  await page.getByRole("button", { name: "Log session", exact: true }).click();
  const form = page.getByRole("form", { name: "Log session", exact: true });
  await form.getByRole("button", { name: "Sparring", exact: true }).click();
  await form.getByRole("button", { name: "45", exact: true }).click();
  await form.getByRole("button", { name: effort, exact: true }).click();
  await form.getByRole("button", { name: "Save Session", exact: true }).click();
  await expect(page.getByRole("dialog", { name: "Log session", exact: true })).toHaveCount(0);
}

for (const width of [320, 390, 1280]) {
  test(`manual sparring offers the shared follow-up, prefilled but never with invented rounds (${width}px)`, async ({ page, baseURL }) => {
    await page.setViewportSize({ width, height: 844 });
    const writes = await setup(page, baseURL!, { path: "tracking_first" });
    await page.goto("/today");
    await logSparring(page, "Hard");
    const prompt = page.getByRole("dialog", { name: "Log your sparring" });
    await expect(prompt).toBeVisible();
    await expect(prompt).toContainText("Session saved. This is optional.");
    // The follow-up is the Log training sheet's size, not a long card on Today.
    expect((await prompt.boundingBox())!.height).toBeLessThanOrEqual(640);
    await expect(prompt.locator(".sparring-log-rounds-value")).toHaveText("–");
    await expect(prompt.getByRole("button", { name: "Hard", exact: true }).first()).toHaveAttribute("aria-pressed", "true");
    await prompt.getByRole("button", { name: "More rounds" }).click();
    await prompt.getByRole("button", { name: "More rounds" }).click();
    await prompt.getByRole("group", { name: "Head contact" }).getByRole("button", { name: "Light", exact: true }).click();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    expect((await new AxeBuilder({ page }).include("main").analyze()).violations).toEqual([]);
    await page.screenshot({ path: test.info().outputPath(`manual-sparring-${width}.png`) });
    await prompt.getByRole("button", { name: "Save", exact: true }).click();
    await expect(prompt).toHaveCount(0);
    const [manual, detail] = writes;
    expect(manual).toMatchObject({ activity: "sparring", effort: "hard" });
    expect(detail).toMatchObject({ source: "free", plan_id: null, planned_intensity: null, external_session_id: "manual-0",
      intensity: "hard", rounds_completed: 2, head_contact: "light", rocked: false });
    expect(detail.client_request_id).toEqual(expect.any(String));
    expect(writes).toHaveLength(2);
  });
}

test("skipping the sparring follow-up keeps the basic training log", async ({ page, baseURL }) => {
  const writes = await setup(page, baseURL!, { path: "tracking_first" });
  await page.goto("/today");
  await logSparring(page, "Easy");
  const prompt = page.getByRole("dialog", { name: "Log your sparring" });
  await expect(prompt.getByRole("group", { name: "How hard was it?" }).getByRole("button", { name: "Light", exact: true })).toHaveAttribute("aria-pressed", "true");
  await prompt.getByRole("button", { name: "Skip", exact: true }).click();
  await expect(prompt).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Repeat last session", exact: true })).toContainText("Sparring");
  expect(writes).toHaveLength(1);
});

test("a rocked report shows the safety notice at once and Today stops leading with anything else", async ({ page, baseURL }) => {
  const writes = await setup(page, baseURL!, { path: "tracking_first" });
  await page.goto("/today");
  await logSparring(page, "Moderate");
  const prompt = page.getByRole("dialog", { name: "Log your sparring" });
  await prompt.getByRole("button", { name: "More rounds" }).click();
  await prompt.getByRole("group", { name: "Head contact" }).getByRole("button", { name: "A lot", exact: true }).click();
  await prompt.getByRole("group", { name: "Got rocked or dropped?" }).getByRole("button", { name: "Yes", exact: true }).click();
  await expect(prompt.getByRole("alert")).toContainText("No more contact today");
  await prompt.getByRole("button", { name: "Save", exact: true }).click();
  const saved = page.getByRole("dialog", { name: "Sparring logged" });
  await expect(saved.getByRole("alert")).toContainText("No more contact today");
  // Decided days fold to a slim line that keeps the instruction in view.
  await expect(page.locator("section.today-shell")).toContainText("No more contact today");
  expect(writes.filter(row => "head_contact" in row)).toHaveLength(1);
  await page.screenshot({ path: test.info().outputPath("rocked-today.png"), fullPage: true });
});

for (const width of [320, 390, 1280]) {
  test(`a plan-free athlete completes a real daily check-in that survives reload (${width}px)`, async ({ page, baseURL }) => {
    await page.setViewportSize({ width, height: 844 });
    const writes = await setup(page, baseURL!, { path: "tracking_first" });
    await page.goto("/today");
    const checkin = page.locator("#today-checkin");
    await expect(checkin).toBeVisible();
    expect((await new AxeBuilder({ page }).include("main").analyze()).violations).toEqual([]);
    await checkin.getByRole("button", { name: "Submit check-in", exact: true }).click();
    // A green result is the static status line with its instruction.
    const status = page.locator("section.today-shell");
    await expect(status).toContainText("Train as your coach plans");
    await expect(status).not.toContainText("medical clearance");
    await expect(status).not.toContainText(/Session unchanged|planned session/);
    expect(writes[0]).not.toHaveProperty("plan_id");
    expect(writes[0]).not.toHaveProperty("phase");
    await page.reload();
    await expect(page.locator("#today-checkin")).toHaveCount(0);
    // All clear: the status tiles fold into one row of ticks under the verdict.
    await expect(page.getByRole("list", { name: "Today command status" })).toHaveCount(0);
    // Green is a static status line, no dropdown, with its instruction in view.
    await expect(page.locator("[data-verdict]")).toHaveText("Green light");
    await expect(page.locator("details [data-verdict]")).toHaveCount(0);
    await expect(page.locator("section.today-shell")).toContainText("Train as your coach plans");
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await page.screenshot({ path: test.info().outputPath(`plan-free-checkin-${width}.png`), fullPage: true });
  });
}

test("a plan-free athlete reporting high pain is pulled back, not cleared", async ({ page, baseURL }) => {
  await setup(page, baseURL!, { path: "tracking_first" });
  await page.goto("/today");
  const checkin = page.locator("#today-checkin");
  await checkin.getByRole("group", { name: "Pain", exact: true }).getByRole("button", { name: "High", exact: true }).click();
  await checkin.getByRole("button", { name: "Submit check-in", exact: true }).click();
  await expect(page.locator("section.today-shell")).toContainText("Use rehab or easy mobility only");
  await expect(page.locator("section.today-shell")).not.toContainText("Train as your coach plans");
});

for (const width of [320, 390, 1280]) {
  test(`sign-up asks the sport first, then the start, and the log shows that sport (${width}px)`, async ({ page, baseURL }) => {
    await page.setViewportSize({ width, height: 844 });
    const errors: string[] = []; page.on("pageerror", e => errors.push(e.message));
    const writes = await setup(page, baseURL!, { sports: [] });
    await page.goto("/get-started");
    // One page: a compact sport pill row, then the two ways to start.
    await expect(page.getByRole("heading", { name: "How would you like to start?" })).toBeVisible();
    const sports = page.getByRole("group", { name: "Your sport" });
    await expect(sports.getByRole("button")).toHaveText(["Boxing", "Muay Thai", "Kickboxing", "MMA", "BJJ", "Wrestling", "Other"]);
    await expect(sports.locator('[aria-pressed="true"]')).toHaveCount(0);
    const pill = (await sports.getByRole("button").first().boundingBox())!;
    expect(pill.height).toBeLessThanOrEqual(44);
    // Starting without a sport asks for one and saves nothing.
    await page.getByRole("button", { name: /Track my training/ }).click();
    const hint = page.getByRole("alert").filter({ hasText: "Pick your sport first." });
    await expect(hint).toBeVisible();
    await expect(sports.getByRole("button", { name: "Boxing", exact: true })).toBeFocused();
    expect(writes).toHaveLength(0);
    expect((await new AxeBuilder({ page }).include("main").analyze()).violations).toEqual([]);
    await sports.getByRole("button", { name: "BJJ", exact: true }).click();
    await sports.getByRole("button", { name: "Muay Thai", exact: true }).click();
    await expect(sports.locator('[aria-pressed="true"]')).toHaveText(["Muay Thai"]);
    await expect(hint).toHaveCount(0);
    await page.screenshot({ path: test.info().outputPath(`start-${width}.png`) });
    await page.getByRole("button", { name: /Track my training/ }).click();
    // Tracking athletes land on Home; logging lives on Today.
    await expect(page).toHaveURL(/\/$/);
    await page.goto("/today");
    expect(writes[0]).toEqual({ starting_path: "tracking_first", technical_style: ["muay_thai"] });
    await page.getByRole("button", { name: "Log session", exact: true }).click();
    const form = page.getByRole("form", { name: "Log session", exact: true });
    const activity = form.getByRole("group", { name: "Activity", exact: true });
    await expect(activity.locator("[data-activity]")).toHaveText(["Pads", "Bag work", "Clinch", "Technical drills", "Sparring", "Strength", "Conditioning", "Running", "Other"]);
    await activity.getByRole("button", { name: "Clinch", exact: true }).click();
    await form.getByRole("button", { name: "60", exact: true }).click();
    await form.getByRole("button", { name: "Hard", exact: true }).click();
    expect((await new AxeBuilder({ page }).include("dialog").analyze()).violations).toEqual([]);
    await page.screenshot({ path: test.info().outputPath(`muay-thai-log-${width}.png`) });
    await form.getByRole("button", { name: "Save Session", exact: true }).click();
    await expect(page.getByRole("dialog", { name: "Log session", exact: true })).toHaveCount(0);
    expect(writes.at(-1)).toMatchObject({ activity: "other", sport: "muay_thai", session_type: "clinch", duration_minutes: 60, effort: "hard" });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    expect(errors).toEqual([]);
  });
}

test("Other sport keeps the original log choices and saves no sport", async ({ page, baseURL }) => {
  const writes = await setup(page, baseURL!, { sports: [] });
  await page.goto("/get-started");
  await page.getByRole("button", { name: "Other", exact: true }).click();
  await page.getByRole("button", { name: /Track my training/ }).click();
  // Tracking athletes land on Home; logging lives on Today.
  await expect(page).toHaveURL(/\/$/);
  await page.goto("/today");
  expect(writes[0]).toEqual({ starting_path: "tracking_first" });
  await page.getByRole("button", { name: "Log session", exact: true }).click();
  await expect(page.getByRole("group", { name: "Activity", exact: true }).locator("[data-activity]"))
    .toHaveText(["Boxing", "Sparring", "Strength", "Conditioning", "Running", "Other"]);
});

test("a tracking athlete with nothing logged gets a first-session CTA on Home", async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await setup(page, baseURL!, { path: "tracking_first" });
  await page.goto("/");
  await expect(page).toHaveURL(/\/$/);
  const hero = page.locator(".overview-decision-lead");
  await expect(hero.getByRole("heading", { level: 1 })).toHaveText("How are you today?");
  await expect(hero.getByRole("link", { name: "Check in" })).toHaveAttribute("href", "/today#today-checkin");
  await expect(page.getByText("Build your fight camp in minutes.")).toHaveCount(0);
  await expect(page.getByText("Fight countdown")).toHaveCount(0);
  await expect(page.getByLabel("Training status")).toContainText("0 sessions");
  await page.screenshot({ path: test.info().outputPath("tracking-home-empty.png") });
});


test("Daily Watch only reveals once when a completed session moves it to the other column", async ({ page, baseURL }) => {
  const fixture = { activePlan: true, plan: true, scheduledSession: "today" as const, dailyWatch: true, loggedSession: false };
  await setup(page, baseURL!, fixture);
  await page.goto("/today");
  const watch = page.getByRole("region", { name: "Today's Watch" });
  const mark = watch.locator("[data-watch-mark]");
  await expect(mark).toHaveAttribute("data-state", "locked");
  const original = await mark.elementHandle();
  let releaseRefresh!: () => void;
  const pending = new Promise<void>(resolve => { releaseRefresh = resolve; });
  await page.route("**/api/today", async route => { await pending; await route.fallback(); }, { times: 1 });
  try {
    await page.getByRole("button", { name: "Submit check-in" }).click();
    await expect(watch.locator("[data-reveal]")).toHaveCount(1);
    fixture.loggedSession = true;
  } finally {
    releaseRefresh();
  }
  await expect.poll(() => original!.evaluate(el => el.isConnected)).toBe(false);
  await expect(mark).toHaveAttribute("data-state", "unlocked");
  await expect(watch.locator("[data-reveal]")).toHaveCount(0);
  await page.reload();
  await expect(mark).toHaveAttribute("data-state", "unlocked");
  await expect(watch.locator("[data-reveal]")).toHaveCount(0);

  await page.goto("/");
  await page.goto("/today");
  await expect(mark).toHaveAttribute("data-state", "unlocked");
  await expect(watch.locator("[data-reveal]")).toHaveCount(0);

  await setup(page, baseURL!, { ...fixture, trainingDay: "2026-10-19", loggedSession: false });
  await page.reload();
  await expect(mark).toHaveAttribute("data-state", "locked");
  await page.getByRole("button", { name: "Submit check-in" }).click();
  await expect(watch.locator("[data-reveal]")).toHaveCount(1);
});

for (const [width, appearance] of [[320, "dark"], [320, "light"], [390, "dark"], [390, "light"], [1280, "dark"], [1280, "light"]] as const) {
  test(`Daily Watch fits a long insight after check-in at ${width}px in ${appearance} mode`, async ({ page, baseURL }) => {
    await page.setViewportSize({ width, height: 740 });
    await page.emulateMedia({ reducedMotion: appearance === "light" ? "no-preference" : "reduce" });
    const training = appearance === "dark";
    const legacyWatch = !training && width === 320;
    await setup(page, baseURL!, { activePlan: true, plan: true, path: "plan_first", dailyWatch: true, appearance, legacyWatch,
      scheduledSession: training ? "today" : "next", recoveryDay: !training, startableSession: training });
    await page.goto("/today");
    const watch = page.getByRole("region", { name: "Today's Watch" });
    await expect(watch.getByRole("link", { name: "Lxcked · Check in to unlxck" })).toHaveAttribute("href", "#today-checkin");
    await expect(page.locator("html")).toHaveAttribute("data-theme", appearance);
    // An open section between dividers on the page, not a filled card.
    await expect(watch).toHaveCSS("background-color", "rgba(0, 0, 0, 0)");
    const lock = watch.getByRole("link", { name: "Lxcked · Check in to unlxck" }).locator("[data-watch-mark]");
    await expect(lock).toBeVisible();
    await expect(lock).toHaveAttribute("data-state", "locked");
    await expect(lock.locator("path")).toHaveCount(2);
    await expect(watch.getByText(longWatch.title)).toHaveCSS("visibility", "visible");
    await expect(watch.getByRole("heading", { name: longWatch.title })).toHaveCount(0);
    await expect(watch.getByRole("button", { name: "Open today's Watch" })).toHaveCount(0);
    const lockedHeight = (await watch.boundingBox())?.height;
    const submit = page.locator("#today-checkin").getByRole("button", { name: "Submit check-in" });
    await page.route("**/api/today/checkin", route => route.fulfill({
      status: 422, json: { detail: "Check-in could not be saved." },
    }), { times: 1 });
    await submit.click();
    await expect(page.getByText("Check-in could not be saved.")).toBeVisible();
    await expect(watch.getByRole("link", { name: "Lxcked · Check in to unlxck" })).toBeVisible();
    let releaseSave!: () => void;
    const pendingSave = new Promise<void>(resolve => { releaseSave = resolve; });
    let releaseRefresh!: () => void;
    const pendingRefresh = new Promise<void>(resolve => { releaseRefresh = resolve; });
    await page.route("**/api/today/checkin", async route => {
      await pendingSave;
      await route.fallback();
    }, { times: 1 });
    await page.route("**/api/today", async route => {
      await pendingRefresh;
      await route.fallback();
    }, { times: 1 });
    await submit.click();
    try {
      await expect(watch.getByRole("link", { name: "Lxcked · Check in to unlxck" })).toBeInViewport();
      await expect(watch.locator("[data-watch-mark]")).toBeInViewport({ ratio: 1 });
      await expect(watch.getByRole("button", { name: "Open today's Watch" })).toHaveCount(0);
      if (width === 390) await watch.screenshot({ path: test.info().outputPath("watch-saving.png") });
      releaseSave();
      await expect(watch.getByRole("heading", { name: longWatch.title })).toBeVisible();
      await expect(watch).toBeInViewport({ ratio: 1 });
      await expect(submit).toHaveCount(0);
    } finally {
      releaseSave();
      releaseRefresh();
    }
    await expect(lock).toHaveCount(0);
    await expect(watch.getByRole("heading", { name: longWatch.title }).locator("..")).toHaveCSS("filter", /^(none|blur\(0px\))$/);
    await expect(watch.getByText(longWatch.insight, { exact: true })).toHaveCount(0);
    expect((await watch.boundingBox())?.height).toBe(lockedHeight);
    expect(await watch.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true);
    await page.reload();
    await expect(watch.getByRole("heading", { name: longWatch.title })).toBeVisible();
    await expect(watch.getByRole("link", { name: /Check in to unlxck/ })).toHaveCount(0);
    // One quiet camp note sits under the unlocked Watch; closing it holds for the day.
    const note = page.getByRole("complementary", { name: "Camp note" });
    await expect(note).toBeVisible();
    if (width === 390) await page.locator("#today-watch, section[aria-labelledby='daily-watch-heading']").first()
      .evaluate(el => el.scrollIntoView({ block: "center" }));
    if (width === 390) await page.screenshot({ path: test.info().outputPath(`camp-note-${appearance}.png`) });
    // One line until tapped open.
    const noteText = note.getByRole("button", { name: /^Camp note/ });
    // A tip too long for the line glides across so it reads without a tap.
    if (width === 390 && appearance === "light") {
      await expect(noteText).toHaveAttribute("data-scroll", "true");
      // It really moves: the track ends up somewhere else a few seconds on.
      const track = noteText.locator("span").first();
      const start = await track.evaluate(el => new DOMMatrix(getComputedStyle(el).transform).m41);
      await page.waitForTimeout(4000);
      expect(await track.evaluate(el => new DOMMatrix(getComputedStyle(el).transform).m41)).toBeLessThan(start - 5);
      await page.screenshot({ path: test.info().outputPath("camp-note-scrolling.png") });
    }
    await expect(noteText).toHaveAttribute("aria-expanded", "false");
    expect((await note.boundingBox())!.height).toBeLessThanOrEqual(40);
    await noteText.click();
    await expect(noteText).toHaveAttribute("aria-expanded", "true");
    if (width === 390) await page.screenshot({ path: test.info().outputPath(`camp-note-${appearance}-open.png`) });
    await note.getByRole("button", { name: "Close camp note" }).click();
    await expect(note).toHaveCount(0);
    await page.reload();
    await expect(watch.getByRole("heading", { name: longWatch.title })).toBeVisible();
    await expect(note).toHaveCount(0);
    const sessionCard = page.locator("#today-session");
    const order = await sessionCard.evaluate((card) =>
      Boolean(card.compareDocumentPosition(document.querySelector('[aria-labelledby="daily-watch-heading"]')!) & Node.DOCUMENT_POSITION_FOLLOWING));
    expect(order).toBe(training);
    if (training) {
      await expect(sessionCard.getByRole("button", { name: "Start session" })).toBeVisible();
      await expect(sessionCard).not.toContainText(/Athlete-local training day|Follow the current plan guidance|Not started/);
      if (width === 390) await sessionCard.screenshot({ path: test.info().outputPath("start-session-390.png"), animations: "disabled" });
    }
    const open = watch.getByRole("button", { name: "Open today's Watch" });
    await open.click({ position: { x: 5, y: 5 } });
    const briefing = page.getByRole("dialog", { name: "Today's Watch" });
    await expect(briefing.getByRole("heading", { name: longWatch.title })).toBeVisible();
    await expect(briefing.getByText(longWatch.insight, { exact: true })).toBeVisible();
    await expect(briefing.getByRole("heading", { name: "Your mission" })).toHaveCount(legacyWatch ? 0 : 1);
    await expect(briefing.getByRole("listitem")).toHaveText(legacyWatch ? [] : longWatch.instructions);
    expect(await briefing.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true);
    await page.screenshot({ path: test.info().outputPath("watch-briefing.png"), animations: "disabled" });
    await page.keyboard.press("Escape");
    await expect(briefing).toHaveCount(0);
    await open.click();
    await briefing.getByRole("button", { name: training ? "Preview today’s session" : "Back to Today" }).last().click();
    await expect(briefing).toHaveCount(0);
    if (training) {
      const session = page.getByRole("dialog");
      await expect(session).toContainText("Hard sparring");
      await session.getByRole("button", { name: "Back to Today" }).click();
    }
    await expect(page.getByRole("dialog")).toHaveCount(0);
    await expect(open).toBeVisible();
  });
}

for (const [width, appearance] of [[320, "dark"], [320, "light"], [1280, "dark"], [1280, "light"]] as const) {
  test(`Fight IQ unlocks, answers and revisits at ${width}px in ${appearance}`, async ({ page, baseURL }) => {
    await page.setViewportSize({ width, height: 740 });
    await page.emulateMedia({ reducedMotion: width === 320 ? "reduce" : "no-preference" });
    await page.addInitScript(() => {
      const start = OscillatorNode.prototype.start;
      OscillatorNode.prototype.start = function (when) {
        const notes = JSON.parse(sessionStorage.getItem("test-fight-iq-notes") ?? "[]") as number[];
        sessionStorage.setItem("test-fight-iq-notes", JSON.stringify([...notes, this.frequency.value]));
        start.call(this, when);
      };
    });
    await setup(page, baseURL!, { activePlan: true, plan: true, path: "plan_first",
      dailyWatch: true, fightIQ: true, appearance, scheduledSession: "today", startableSession: true });
    await page.goto("/today");
    const watch = page.getByRole("region", { name: "Today's Watch" });
    const open = watch.getByRole("button", { name: "Open today's Watch" });
    const dialog = page.getByRole("dialog", { name: "Today's Watch" });
    const options = dialog.getByRole("group", { name: fightIQ.insight }).getByRole("button");
    const preview = dialog.getByRole("button", { name: "Preview today’s session" });
    const answerIndex = width === 320 ? 0 : 1;
    const selected = options.nth(answerIndex);
    const verdict = dialog.getByRole("heading", { name: answerIndex === 1 ? "Sharp read." : "Read. Adapt." });
    const answerKey = "unlxck:watch-answer:v1:athlete-1:2026-10-18:boxing.distance_striker.001";

    const blockAnswerWrite = width === 320 && appearance === "light";
    const staleAnswer = "An option from a previous version";
    await page.evaluate(({ answerKey, staleAnswer, blockAnswerWrite }) => {
      localStorage.setItem(answerKey, staleAnswer);
      if (blockAnswerWrite) {
        const setItem = Storage.prototype.setItem;
        Storage.prototype.setItem = function (key, value) {
          if (key === answerKey) throw new DOMException("Storage full", "QuotaExceededError");
          setItem.call(this, key, value);
        };
      }
    }, { answerKey, staleAnswer, blockAnswerWrite });

    await page.evaluate(answer => {
      for (const [athlete, day, key] of [
        ["another-athlete", "2026-10-18", "boxing.distance_striker.001"],
        ["athlete-1", "2026-10-17", "boxing.distance_striker.001"],
        ["athlete-1", "2026-10-18", "boxing.distance_striker.002"],
      ]) {
        localStorage.setItem(`unlxck:watch-answer:v1:${athlete}:${day}:${key}`, answer);
      }
    }, fightIQ.fight_iq.options[1]);
    await expect(page.locator("html")).toHaveAttribute("data-theme", appearance);
    await expect(watch.getByRole("link", { name: /Check in to unlxck/ })).toBeVisible();
    await expect(watch.getByRole("heading", { name: fightIQ.title })).toHaveCount(0);
    await expect(open).toHaveCount(0);
    await page.getByRole("button", { name: "Submit check-in" }).click();
    await expect(watch.getByText("Answer today’s question")).toBeVisible();
    await expect(page.getByRole("button", { name: "Start session", exact: true })).toBeVisible();

    await open.click();
    await expect(options).toHaveCount(3);
    await expect(options).toContainText(fightIQ.fight_iq.options);
    await expect(dialog.getByRole("heading", { name: "Explanation" })).toHaveCount(0);
    await preview.click();
    await expect(page.getByRole("dialog")).toContainText("Hard sparring");
    await page.getByRole("button", { name: "Back to Today" }).click();
    await expect(watch).not.toHaveAttribute("data-studied");
    expect(await page.evaluate(key => localStorage.getItem(key), answerKey)).toBe(staleAnswer);

    await open.click();
    await expect(preview).toBeEnabled();
    expect((await new AxeBuilder({ page }).include('[role="dialog"]').analyze()).violations).toEqual([]);
    const sounds = dialog.getByRole("button", { name: /^Sound (on|off)$/ });
    await expect(sounds).toHaveAccessibleName("Sound on");
    // Notes heard before sound is switched off (the waiting heartbeat) are fine.
    let notesBeforeSoundOff = 0;
    if (appearance === "light") {
      await sounds.click();
      await expect(sounds).toHaveAccessibleName("Sound off");
      notesBeforeSoundOff = await page.evaluate(() => (JSON.parse(sessionStorage.getItem("test-fight-iq-notes") ?? "[]") as number[]).length);
    }
    const lockIn = dialog.getByRole("button", { name: "Lxck in answer" });
    await expect(lockIn).toBeDisabled();
    // Picking only selects: the other option can still be chosen before locking in.
    await options.nth(2).click();
    await expect(options.nth(2)).toHaveAttribute("aria-pressed", "true");
    await selected.focus();
    await page.keyboard.press("Enter");
    await expect(selected).toHaveAttribute("aria-pressed", "true");
    await expect(options.nth(2)).toHaveAttribute("aria-pressed", "false");
    await expect(dialog.getByRole("heading", { name: fightIQ.title })).toBeVisible();
    await lockIn.focus();
    await page.keyboard.press("Enter");
    if (width === 1280) {
      await expect(dialog.locator('svg[data-outcome="correct"]')).toBeVisible();
    }
    await expect(verdict).toBeFocused();
    await expect(options).toHaveCount(0);
    await expect(dialog.getByText(fightIQ.fight_iq.options[1], { exact: true })).toBeVisible();
    await expect(dialog.getByText(fightIQ.fight_iq.explanation)).toBeVisible();
    // The takeaway is read out straight away and decrypts on screen a beat later.
    await expect(dialog.locator(".sr-only", { hasText: fightIQ.fight_iq.takeaway })).toHaveCount(1);
    await expect(dialog.locator(".unlock-glitch")).toHaveText(fightIQ.fight_iq.takeaway, { timeout: 5000 });
    expect(await page.evaluate(key => localStorage.getItem(key), answerKey)).toBe(blockAnswerWrite ? staleAnswer : fightIQ.fight_iq.options[answerIndex]);
    const notes = (await page.evaluate(() => JSON.parse(sessionStorage.getItem("test-fight-iq-notes") ?? "[]") as number[]))
      .map(Math.round);
    if (appearance === "light") {
      // Nothing plays once sound is off: no heartbeat and no answer sound.
      expect(notes.slice(notesBeforeSoundOff)).toEqual([]);
    } else if (answerIndex === 1) {
      // A correct read rings a bright high note.
      expect(notes).toContain(988);
    } else {
      // A miss lands as a low thud, with no bright note.
      expect(notes).toContain(120);
      expect(notes).not.toContain(988);
    }
    expect(await dialog.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true);
    expect((await new AxeBuilder({ page }).include('[role="dialog"]').analyze()).violations).toEqual([]);

    await page.keyboard.press("Escape");
    await expect(dialog).toHaveCount(0);
    await expect(open).toBeFocused();
    if (!blockAnswerWrite) await page.reload();
    await expect(watch.getByText("View result →")).toBeVisible();
    expect((await watch.boundingBox())!.height).toBeLessThan(105);
    await open.click();
    await expect(verdict).toBeFocused();
    await expect(dialog.getByText(fightIQ.fight_iq.options[answerIndex], { exact: true })).toBeVisible();
    await expect(dialog.locator(".unlock-glitch")).toHaveText(fightIQ.fight_iq.takeaway, { timeout: 5000 });
    await page.screenshot({ path: test.info().outputPath("fight-iq-result.png"), animations: "disabled" });
  });
}

test("Today shows a compact completion status above the next session", async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await setup(page, baseURL!, {
    activePlan: true, plan: true, path: "plan_first", scheduledSession: "next", loggedSession: true, dailyWatch: true,
  });
  await page.goto("/today");
  await page.getByRole("button", { name: "Submit check-in", exact: true }).click();
  const verdict = page.locator(".today-shell");
  const completion = verdict.getByText("Session completed", { exact: true });
  await expect(verdict.getByText("Green light", { exact: true })).toBeVisible();
  await expect(completion).toBeVisible();
  const watch = page.getByRole("region", { name: "Today's Watch" });
  await expect(watch.getByRole("heading", { name: longWatch.title }).locator("..")).toHaveCSS("filter", /^(none|blur\(0px\))$/);
  expect(await completion.evaluate(status =>
    Boolean(status.compareDocumentPosition(document.querySelector('[aria-labelledby="daily-watch-heading"]')!) & Node.DOCUMENT_POSITION_FOLLOWING))).toBe(true);
  await expect(verdict.getByRole("progressbar")).toHaveCount(0);
  await expect(verdict).not.toContainText(/This week|XP to level/i);
  await expect(page.getByRole("region", { name: "Notifications" })).not.toContainText("Session complete");
  await expect(page.locator("#today-session")).toBeVisible();
  expect(await completion.evaluate(card =>
    Boolean(card.compareDocumentPosition(document.getElementById("today-session")!) & Node.DOCUMENT_POSITION_FOLLOWING))).toBe(true);
  await page.screenshot({ path: test.info().outputPath("session-status-mobile.png") });
});

test("a session save shows only its own XP and the toast leaves with Today", async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await setup(page, baseURL!, {
    activePlan: true, plan: true, path: "plan_first", scheduledSession: "today",
    startableSession: true, startedSession: true, consent: false,
  });
  const award = { id: "this-session", action: "planned_session_completed", amount: 50, awarded_at: "2026-10-18T10:00:00Z" };
  const other = { ...award, id: "other-session", amount: 25 };
  let saved = false;
  let writes = 0;
  let releaseProgress!: () => void;
  const delayedProgress = new Promise<void>((resolve) => { releaseProgress = resolve; });
  await page.route("**/api/xp/progress", async (route) => {
    const afterSave = saved;
    if (afterSave) await delayedProgress;
    await route.fulfill({ json: {
      state: { total_xp: afterSave ? 175 : 100, recent_awards: afterSave ? [award, other] : [], last_daily_login_date: null },
      streaks: {}, opportunities: [], current_week: null, major_milestones: [],
    } });
  });
  await page.route("**/api/today/session-completion", async (route) => {
    writes += 1;
    const body = route.request().postDataJSON();
    expect(body.session_id).toBe("sparring-1");
    if (writes === 1) {
      await route.fulfill({ status: 422, json: { detail: "Could not save. Try again." } });
      return;
    }
    saved = true;
    await route.fulfill({ status: 201, json: {
      completion: { id: "completion-1" }, completion_status: "done", session_xp_awards: [award],
    } });
  });

  await page.goto("/today");
  await page.getByRole("button", { name: "Finish session", exact: true }).click();
  const review = page.locator(".today-review-root");
  await review.getByRole("slider", { name: "Session effort" }).press("ArrowRight");
  await review.getByText("Add notes", { exact: true }).click();
  await review.getByRole("textbox", { name: "Session Notes (optional)" }).fill("Keep my reset deliberate.");
  const save = review.getByRole("button", { name: "Save session", exact: true });
  const notifications = page.getByRole("region", { name: "Notifications" });
  try {
    await save.click();
    await expect(notifications).toContainText("Could not save. Try again.");
    await expect(review.getByRole("textbox", { name: "Session Notes (optional)" })).toHaveValue("Keep my reset deliberate.");
    await expect(notifications.locator(".toast-suffix")).toHaveCount(0);
    await notifications.getByRole("button", { name: "Dismiss notification" }).click();
    await Promise.all([
      page.waitForFunction(() => document.querySelector(".toast-mark path:nth-of-type(2)")?.getAttribute("transform")?.includes("translate(")),
      save.click(),
    ]);
    const reward = notifications.locator(".toast").filter({ hasText: "Session complete" });
    await expect(reward).toHaveCount(1);
    await expect(reward.locator(".toast-suffix")).toHaveText("· +50 XP", { useInnerText: true });
    await expect(reward.locator(".toast-mark")).toHaveAttribute("width", "38");
    await expect(reward.locator(".toast-mark path").nth(1)).toHaveAttribute("transform", "rotate(11.88 85.06 73.03)");
    await expect(review).toHaveCount(0);
    await expect(page.locator(".fade-through")).toHaveCount(0);
    expect(writes).toBe(2);
    await page.screenshot({ path: test.info().outputPath("session-completion-mobile.png") });
    await page.getByRole("link", { name: "Home", exact: true }).last().click();
    await expect(page).toHaveURL(/\/$/);
    const progress = page.waitForResponse((response) => response.url().endsWith("/api/xp/progress"));
    releaseProgress();
    await progress;
    await expect(notifications).not.toContainText(/Session complete|\+50 XP|\+75 XP/);
  } finally {
    releaseProgress();
  }
});
