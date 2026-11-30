import { expect, test, type Page } from "@playwright/test";
import { mkdirSync } from "node:fs";
import path from "node:path";
import fixtures from "./fixtures/rehab-today.json";
import bankFixtures from "./fixtures/rehab-bank-publication.json";
import progressionFixtures from "./fixtures/rehab-progression.json";
import expansionFixtures from "./fixtures/rehab-restore-expansion.json";
import { isolateFromNetwork } from "./support";
import pathways from "../../data/rehab_pathways.json";

// Synthetic payloads exported from GET /api/today, not hand-authored eligibility.
const bruise = pathways.profiles.find(profile => profile.policy_id === "shoulder_contusion")!.prescriptions
  .find(prescription => prescription.drill_id === "shoulder_contusion_recovery_support")!;
const cases = { chest: fixtures.chest, achilles: fixtures.achilles, ...bankFixtures, ...progressionFixtures, ...expansionFixtures };
async function setup(page: Page, baseURL: string, name: keyof typeof cases, videoId?: string, readinessHold = false, showBruise = false, appearance: "light" | "dark" = "dark", exerciseKey?: string) {
  await isolateFromNetwork(page, baseURL);
  const { view, profile: sourceProfile } = structuredClone(cases[name]);
  // Presentation regression: change today's schedule only, preserving the
  // API-exported LOAD eligibility and entry decision.
  if (readinessHold) Object.assign(view.open_injuries[0].rehab_decision.schedule, {
    state: "held", reason: "Complete today's check-in and follow its training guidance.", next_due_day: null,
  });
  const profile = { ...sourceProfile, profile: { ...sourceProfile.profile, appearance_mode: appearance, private_trial_ack_at: "2026-10-05T12:00:00Z" } };
  const now = new Date(`${view.today.training_day}T12:05:00Z`);
  await page.clock.setFixedTime(now);
  const key = `sb-${new URL(process.env.NEXT_PUBLIC_SUPABASE_URL ?? "https://stub.supabase.co").hostname.split(".")[0]}-auth-token`;
  await page.addInitScript(([key, value]) => localStorage.setItem(key, value), [key, JSON.stringify({
    access_token: "athlete-token", refresh_token: "fixture", token_type: "bearer", expires_at: now.getTime() / 1000 + 86400,
    user: { id: profile.profile.athlete_id, email: "fixture@example.com", aud: "authenticated", role: "authenticated", app_metadata: {}, user_metadata: {} },
  })]);
  const block = view.live_prescription.session.blocks[0];
  if (showBruise) Object.assign(block, {
    display_name: "Shoulder contusion protection guidance", title: "Shoulder contusion protection guidance",
    rehab_drill_id: bruise.drill_id, instructions: bruise.instructions, stop_rules: bruise.stop_when,
    source_references: bruise.sources, frequency: bruise.frequency,
  });
  if (exerciseKey) {
    block.exercise_key = exerciseKey;
    delete (view.exercise_media as Record<string, unknown>)[`exercise:${exerciseKey}`];
  }
  if (videoId) Object.assign(view.exercise_media, { [`exercise:${block.exercise_key}`]: {
    provider: "youtube", video_id: videoId, start_s: 0, source: "curated",
  } });
  const writes: Record<string, unknown>[] = [];
  await page.route("**/api/**", async route => {
    const request = route.request(); const url = new URL(request.url());
    const json = (body: unknown, status = 200) => route.fulfill({ status, json: body });
    if (url.pathname === "/api/me") return json(profile);
    if (url.pathname === "/api/today") return json(view);
    if (url.pathname === `/api/plans/${view.active_plan.id}`) return json({
      plan_id: view.active_plan.id, status: "ready", created_at: "2026-10-05T12:00:00Z", outputs: {
        structured_plan: { weeks: [{ week_index: 1, phase_label: "GPP", days: [{ date: view.today.training_day, weekday: "Mon", sessions: [view.live_prescription.session] }] }] },
      },
    });
    if (url.pathname === "/api/today/session-completion") {
      const payload = request.postDataJSON(); writes.push(payload);
      view.today.completion_status = payload.status;
      Object.assign(view.live_prescription.session, { completion_status: payload.status });
      if (payload.status === "done") view.open_injuries[0].rehab_decision.schedule.state = "already_completed";
      return json({ completion: { ...payload, training_day: view.today.training_day }, completion_status: payload.status,
        landing_session_state: "session_done", rehab_response_prompts: [] }, 201);
    }
    if (url.pathname === "/api/training/history") return json({ sessions: [] });
    if (/session-completions|sparring-logs|exercise-logs|pending/.test(url.pathname)) return json({ completions: [], logs: [], response_sets: [] });
    if (url.pathname === "/api/plans") return json([]);
    return json({});
  });
  const errors: string[] = []; page.on("pageerror", error => errors.push(error.message));
  await page.goto("/today");
  await expect(page.getByRole("button", { name: block.display_name, exact: false }).first()).toBeVisible();
  return { block, view, writes, errors };
}

for (const [name, message] of [
  ["earned_load", "DYNAMIC exercises aren’t available for this injury in UNLXCK yet."],
  ["missing_permission", "Complete rehab on Today, then record how it felt"],
  ["pending_response", "Complete rehab on Today, then record how it felt"],
  ["worsening", "Your injury got worse"],
  ["missing_equipment", "This needs equipment you haven’t listed"],
] as const) {
  test(`actual Today decision explains ${name} at 375px`, async ({ page, baseURL }) => {
    await page.setViewportSize({ width: 375, height: 844 });
    const { errors } = await setup(page, baseURL!, name);
    const summary = page.locator(".today-injury-summary-row");
    if (name === "worsening") {
      await expect(summary).toContainText("Calm");
      await expect(page.locator(".today-injury-item")).toContainText(message);
    } else {
      await expect(summary).not.toContainText(message);
    }
    await summary.click();
    const details = page.getByRole("dialog", { name: "Injury details", exact: true });
    await expect(details).toBeVisible();
    if (name !== "worsening") {
      await expect(details.locator(".injury-stage-meter")).toContainText(message);
      await details.locator("button.injury-progress").click();
      const checks = page.getByRole("dialog", { name: "Progression requirements" });
      await expect(checks).toBeVisible();
      await expect(checks.locator("form, input, select, textarea")).toHaveCount(0);
      if (name === "earned_load") {
        await expect(checks).toContainText("DYNAMIC exercises aren’t available");
        await expect(checks.locator(".injury-requirements")).toHaveCount(0);
      }
      await page.keyboard.press("Escape");
      await expect(checks).toHaveCount(0);
    }
    await page.keyboard.press("Escape");
    await expect(details).toHaveCount(0);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await shot(page, `progression-${name}-375.png`);
    await expect(page).toHaveURL(/\/today$/);
    await expect(page).not.toHaveTitle("");
    expect(errors).toEqual([]);
  });
}

test("a readiness schedule hold keeps LOAD eligibility at 375px", async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 375, height: 844 });
  const { errors } = await setup(page, baseURL!, "earned_load", undefined, true);
  const summary = page.locator(".today-injury-summary-row");
  await expect(summary).toContainText("Load");
  await expect(summary).not.toContainText("Progression is on hold");
  await summary.click();
  await expect(page.locator(".injury-stage-entry")).toContainText("You meet the checks for this LOAD exercise.");
  await expect(page.locator(".today-injury-care")).toContainText("Today’s rehab on hold");
  await expect(page.locator(".today-injury-care")).toContainText("Complete today's check-in");
  await expect(page.locator(".injury-progress")).toHaveAttribute("aria-label", /DYNAMIC exercises aren’t available/);
  await expect(page.locator(".today-injury-care")).not.toContainText("Progression · On hold");
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await shot(page, "readiness-schedule-hold-375.png");
  expect(errors).toEqual([]);
});

async function shot(page: Page, filename: string) {
  const dir = process.env.REHAB_QA_DIR;
  if (dir) { mkdirSync(dir, { recursive: true }); await page.screenshot({ path: path.join(dir, filename), fullPage: false, animations: "disabled" }); }
}

test("shoulder bruise keeps the daily guidance short and its urgent warning visible", async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const { block, errors } = await setup(page, baseURL!, "chest", undefined, false, true);
  await page.getByRole("button", { name: block.display_name, exact: false }).first().click();
  const detail = page.getByRole("dialog");
  await expect(detail.locator(".rehab-guide-pace")).toContainText("Self-paced");
  await expect(detail.locator(".rehab-guide-stop")).toBeVisible();
  await expect(detail.locator(".rehab-guide-warning")).toContainText("Get urgent help");
  const full = detail.getByText(/expanding lump or hematoma/).first();
  await expect(full).toBeHidden();
  await shot(page, "shoulder-bruise-today-390.png");
  await detail.getByText("Safety details", { exact: true }).click();
  await expect(full).toBeVisible();
  await expect(detail.getByRole("list", { name: "Sources" }).getByRole("link")).toHaveCount(bruise.sources.length);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  expect(errors).toEqual([]);
});

for (const width of [375, 1280]) {
  test(`chest RESTORE explains unpublished LOAD without impossible unlock instructions at ${width}px`, async ({ page, baseURL }) => {
    await page.setViewportSize({ width, height: 844 });
    const { block, errors } = await setup(page, baseURL!, "chest");
    await expect(page.locator(".today-injury-summary-row")).toBeVisible();
    await expect(page.locator(".today-injury-summary-row")).toContainText("Restore");
    await page.getByRole("button", { name: block.display_name, exact: false }).first().click();
    const detail = page.getByRole("dialog");
    await expect(detail).toContainText("Self-paced");
    await expect(detail.getByRole("region", { name: "How to perform" })).toBeVisible();
    await expect(detail).not.toContainText("Demo not assigned");
    await expect(detail.locator("iframe, .sp-block-stats")).toHaveCount(0);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await shot(page, `after-chest-exercise-${width}.png`);
    await page.keyboard.press("Escape");
    await page.locator(".today-injury-summary-row").click();
    await page.locator("button.injury-progress").click();
    await expect(page.getByRole("dialog")).toContainText("LOAD exercises aren’t available");
    await expect(page.getByRole("dialog")).not.toContainText(/Complete your|Confirm what|unlock|Closed/);
    await shot(page, `after-chest-progression-${width}.png`);
    expect(errors).toEqual([]);
    await expect(page).toHaveURL(/\/today$/);
    await expect(page).not.toHaveTitle("");
  });
}

test("published Achilles LOAD uses the shared embed and completes with the existing payload on mobile", async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 375, height: 844 });
  const { block, view, writes, errors } = await setup(page, baseURL!, "achilles", "AAAAAAAAAAA");
  // Deterministic IFrame API stand-in: no unrelated real video is fetched.
  await page.evaluate(() => {
    (window as unknown as { YT: unknown }).YT = { PlayerState: { PLAYING: 1, PAUSED: 2, ENDED: 0 },
      Player: class {
        constructor(target: HTMLElement, options: { host: string; videoId: string; events: { onReady: (e: unknown) => void; onStateChange: (e: unknown) => void; onError: () => void } }) {
          const frame = document.createElement("iframe"); frame.title = "Rehab demo fixture";
          frame.dataset.videoId = options.videoId; frame.dataset.host = options.host; target.replaceWith(frame);
          Object.assign(window, { rehabDemoError: options.events.onError });
          queueMicrotask(() => { options.events.onReady({ target: this }); options.events.onStateChange({ target: this, data: 1 }); });
        }
        playVideo() {} destroy() {} getCurrentTime() { return 0; } seekTo() {} setPlaybackRate() {} mute() {} unMute() {}
      },
    };
  });
  await page.getByRole("button", { name: block.display_name, exact: false }).first().click();
  const detail = page.getByRole("dialog");
  // The prescription stays above the demo so it is visible at a glance.
  await expect(detail.locator(".rehab-guide-dose")).toContainText("10 reps");
  await expect(detail.locator(".rehab-guide-dose")).toContainText("1 set");
  await expect(detail.locator(".rehab-guide-how p").first()).toBeVisible();
  expect(await detail.evaluate(element => Boolean(element.querySelector(".rehab-guide-dose")!
    .compareDocumentPosition(element.querySelector(".rehab-guide-demo")!) & Node.DOCUMENT_POSITION_FOLLOWING))).toBe(true);
  await expect(detail).toContainText("Bodyweight only");
  await expect(detail).toContainText("Floor level only");
  await expect(detail).not.toContainText("does not provide training or contact clearance");
  await detail.evaluate(element => { element.scrollTop = 0; });
  await shot(page, "after-achilles-prescription-375.png");
  await detail.getByRole("button", { name: `Play ${block.display_name} demo` }).click();
  await expect(detail.locator("iframe")).toHaveAttribute("data-video-id", "AAAAAAAAAAA");
  await expect(detail.locator("iframe")).toHaveAttribute("data-host", "https://www.youtube-nocookie.com");
  await detail.evaluate(element => { element.scrollTop = 0; });
  await shot(page, "after-achilles-demo-375.png");
  await page.evaluate(() => (window as unknown as { rehabDemoError: () => void }).rehabDemoError());
  await expect(detail).toContainText("Video unavailable here. Follow the instructions above.");
  await expect(detail.getByRole("link", { name: "Watch on YouTube" })).toHaveAttribute("href", "https://www.youtube.com/watch?v=AAAAAAAAAAA");
  await expect(detail).toContainText("Floor level only");
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.keyboard.press("Escape");
  await page.getByRole("group", { name: "Did you complete your rehab?" }).getByRole("button", { name: "Completed", exact: true }).click();
  await expect.poll(() => writes.length).toBe(1);
  expect(writes[0]).toMatchObject({ status: "done", rehab_tracking: "injury_checkin", rehab_performance: "done_as_shown",
    prescription_revision: view.live_prescription.revision, session_id: view.live_prescription.session.session_id });
  await expect(page.getByRole("group", { name: "Did you complete your rehab?" })).toHaveCount(0);
  expect(errors).toEqual([]);
});

test("an invalid demo leaves the actual Today exercise usable", async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 320, height: 844 });
  const { block, errors } = await setup(page, baseURL!, "achilles", "invalid");
  await page.getByRole("button", { name: block.display_name, exact: false }).first().click();
  await expect(page.getByRole("dialog")).not.toContainText("Demo not assigned");
  await expect(page.getByRole("dialog").getByRole("region", { name: "How to perform" })).toBeVisible();
  await expect(page.getByRole("dialog").locator("iframe, .ex-demo")).toHaveCount(0);
  await expect(page.getByRole("dialog").locator(".rehab-guide-dose")).toContainText("10 reps");
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  expect(errors).toEqual([]);
});

// Source-dosed RESTORE options exported from GET /api/today: dose shown, not self-paced.
for (const name of Object.keys(expansionFixtures) as (keyof typeof expansionFixtures)[]) {
  test(`${name}: dosed RESTORE option shows its approved amount and completes once at 320px`, async ({ page, baseURL }) => {
    await page.setViewportSize({ width: 320, height: 844 });
    const { block, view, writes, errors } = await setup(page, baseURL!, name);
    await page.getByRole("button", { name: block.display_name, exact: false }).first().click();
    const detail = page.getByRole("dialog");
    await expect(detail).toContainText(block.display_name);
    await expect(detail.getByRole("region", { name: "How to perform" }).locator("p").first()).toBeVisible();
    await expect(detail).not.toContainText("Self-paced");
    const dose = block.dose as { reps?: number; duration_seconds?: number };
    if (dose.reps) await expect(detail).toContainText(String(dose.reps));
    if (dose.duration_seconds) await expect(detail).toContainText(`${dose.duration_seconds}s`);
    await expect(detail).toContainText(/Stop if|Seek/);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await detail.evaluate(element => { element.scrollTop = 0; });
    await shot(page, `expansion-${name}-320.png`);
    await page.keyboard.press("Escape");
    await page.getByRole("group", { name: "Did you complete your rehab?" }).getByRole("button", { name: "Completed", exact: true }).click();
    await expect.poll(() => writes.length).toBe(1);
    expect(writes[0]).toMatchObject({ status: "done", rehab_tracking: "injury_checkin", rehab_performance: "done_as_shown",
      prescription_revision: view.live_prescription.revision, session_id: view.live_prescription.session.session_id });
    expect(errors).toEqual([]);
  });
}

for (const name of Object.keys(bankFixtures) as (keyof typeof bankFixtures)[]) {
  test(`${name}: bank option uses existing exercise UI and one completion at 320px`, async ({ page, baseURL }) => {
    await page.setViewportSize({ width: 320, height: 844 });
    const { block, view, writes, errors } = await setup(page, baseURL!, name);
    await page.getByRole("button", { name: block.display_name, exact: false }).first().click();
    const detail = page.getByRole("dialog");
    await expect(detail).toContainText(block.display_name);
    await expect(detail).not.toContainText("Demo not assigned");
    await expect(detail.getByRole("region", { name: "How to perform" }).locator("p").first()).toBeVisible();
    if (name === "achilles_tendonitis") {
      await expect(detail).toContainText("10");
      await expect(detail.locator(".rehab-guide-how")).toContainText("No added load.");
      await expect(detail.locator(".rehab-guide-dose")).toContainText("10s hold");
    } else {
      await expect(detail).toContainText("Self-paced");
      await expect(detail.locator(".sp-block-stats")).toHaveCount(0);
    }
    await expect(detail).toContainText(/Stop if|Stop for/);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await detail.evaluate(element => { element.scrollTop = 0; });
    await shot(page, `bank-${name}-320.png`);
    await page.keyboard.press("Escape");
    await page.getByRole("group", { name: "Did you complete your rehab?" }).getByRole("button", { name: "Completed", exact: true }).click();
    await expect.poll(() => writes.length).toBe(1);
    expect(writes[0]).toMatchObject({ status: "done", rehab_tracking: "injury_checkin", rehab_performance: "done_as_shown",
      prescription_revision: view.live_prescription.revision, session_id: view.live_prescription.session.session_id });
    expect(errors).toEqual([]);
  });
}

for (const viewport of [{ width: 375, height: 844 }, { width: 668, height: 488 }, { width: 1280, height: 900 }]) {
  test(`text guide keeps prescription before steps and all limits accessible at ${viewport.width}px`, async ({ page, baseURL }) => {
    await page.setViewportSize(viewport);
    const { block, errors } = await setup(page, baseURL!, "achilles_tendonitis");
    await page.getByRole("button", { name: block.display_name, exact: false }).first().click();
    const detail = page.getByRole("dialog");
    await expect(detail.locator(".rehab-guide-dose")).toContainText("10s hold · 10 reps · Once daily max");
    await expect(detail.locator(".rehab-guide-how p")).toHaveCount(1);
    expect(await detail.evaluate(element => {
      const dose = element.querySelector(".rehab-guide-dose")!;
      const steps = element.querySelector(".rehab-guide-how")!;
      const safety = element.querySelector(".rehab-guide-safety")!;
      return Boolean(dose.compareDocumentPosition(steps) & Node.DOCUMENT_POSITION_FOLLOWING)
        && Boolean(steps.compareDocumentPosition(safety) & Node.DOCUMENT_POSITION_FOLLOWING);
    })).toBe(true);
    await expect(detail).not.toContainText(/Demo not assigned|Full prescription|Cue/);
    await shot(page, `guide-achilles-${viewport.width}.png`);
    const disclosure = detail.locator("details.rehab-guide-details");
    await expect(disclosure).not.toHaveAttribute("open", "");
    await detail.getByText("Safety details", { exact: true }).click();
    const lastLimit = detail.locator(".rehab-guide-safety li").last();
    await lastLimit.scrollIntoViewIfNeeded();
    await expect(lastLimit).toBeVisible();
    await expect(detail).toContainText("No added resistance, step, heel drop, forced stretch or automatic increase.");
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await page.keyboard.press("Escape");
    await expect(detail).toHaveCount(0);
    expect(errors).toEqual([]);
  });
}


for (const width of [375, 1280]) {
  test(`rehab access opens the prescribed exercise at ${width}px`, async ({ page, baseURL }) => {
    await page.setViewportSize({ width, height: 844 });
    const hasDemo = width === 375;
    const { block, errors } = await setup(page, baseURL!, "chest", hasDemo ? "AAAAAAAAAAA" : undefined);
    await page.evaluate(() => window.scrollTo(0, 0));
    await shot(page, `${process.env.REHAB_QA_LABEL ?? "after"}-rehab-access-${width}.png`);
    const injury = page.locator(".today-injury-item").first();
    const access = injury.getByRole("button", { name: "Start rehab", exact: true });
    await access.scrollIntoViewIfNeeded();
    const scrollY = await page.evaluate(() => window.scrollY);
    await access.click();
    const detail = page.getByRole("dialog", { name: block.display_name, exact: true });
    await expect(detail).toBeVisible();
    await expect(page).toHaveURL(/\/today$/);
    await expect(detail.getByRole("button", { name: `Play ${block.display_name} demo` })).toHaveCount(hasDemo ? 1 : 0);
    await page.keyboard.press("Escape");
    await expect(detail).toHaveCount(0);
    await expect(access).toBeFocused();
    expect(await page.evaluate(() => window.scrollY)).toBe(scrollY);
    await access.click();
    await expect(detail.locator(".rehab-guide-how")).toContainText("gently move your shoulder and arm");
    await expect(detail.locator(".rehab-guide-stop")).toBeVisible();
    await expect(detail).not.toContainText(block.instructions);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    expect(errors).toEqual([]);
  });
}

test("rehab access never offers held exercises", async ({ page, baseURL }) => {
  await setup(page, baseURL!, "achilles", undefined, true);
  await page.locator(".today-injury-summary-row").first().click();
  await expect(page.getByRole("button", { name: /Start rehab|Continue rehab/ })).toHaveCount(0);
});

for (const [width, appearance] of [
  [320, "light"], [320, "dark"], [375, "light"], [375, "dark"],
  [390, "light"], [390, "dark"], [1280, "dark"],
] as const) {
  test(`injury details, clearance and editing work at ${width}px in ${appearance} mode`, async ({ page, baseURL }) => {
    await page.setViewportSize({ width, height: 844 });
    const { errors } = await setup(page, baseURL!, "chest", undefined, false, false, appearance);
    await expect(page.locator("html")).toHaveAttribute("data-theme", appearance);
    const injury = page.locator(".today-injury-item").first();
    await expect(injury).toContainText("Restore · Stage 2/5");
    const meter = injury.locator(".injury-stage-meter-steps");
    expect((await meter.boundingBox())!.width).toBeGreaterThan((await injury.boundingBox())!.width * 0.85);
    const trigger = injury.getByRole("button", { name: "Injury details", exact: true });
    await expect(injury.getByRole("button", { name: /^(Change|Report) clearance$/ })).toHaveCount(0);
    await expect(injury.getByText("What do the stages mean?")).toHaveCount(0);
    await trigger.click();
    const details = page.getByRole("dialog", { name: "Injury details", exact: true });
    await expect(details.locator('svg[data-icon="zap"]')).toHaveCount(1);
    const clearance = details.getByRole("button", { name: /^(Change|Report) clearance$/ });
    await expect(clearance).toContainText("Rehab only");
    await expect(clearance).toHaveAccessibleDescription("Rehab only");
    await expect(details.getByText("Restore · Stage 2/5", { exact: true })).toBeVisible();
    await clearance.click();
    const sheet = page.getByRole("dialog", { name: "Clearance & restrictions", exact: true });
    await expect(sheet).toBeVisible();
    await expect(sheet).toContainText("Record what your clinician has approved.");
    await expect(sheet).toContainText("Self-reported clearance. Injury restrictions and safety checks still apply.");
    await expect(sheet.getByRole("radio")).toHaveCount(7);
    await expect(sheet.getByLabel("Full training / contact", { exact: true })).toBeEnabled();
    await expect(sheet.getByRole("button", { name: "Save changes" })).toBeEnabled();
    await shot(page, `injury-clearance-${width}.png`);
    await page.keyboard.press("Escape");
    await expect(sheet).toHaveCount(0);
    await expect(clearance).toBeFocused();
    const guide = details.locator(".injury-stage-guide");
    await guide.locator("summary").click();
    await expect(guide).toContainText("Comfortable movement.");
    await expect(guide).toContainText("Strengthening.");
    await expect(guide).toContainText("Sport-specific rehab.");
    await expect(guide.locator("input, select, button")).toHaveCount(0);
    await shot(page, `injury-stage-guide-${width}.png`);
    await details.getByRole("button", { name: "Edit injury" }).click();
    const editor = page.getByRole("dialog", { name: "Edit injury" });
    const other = editor.getByRole("button", { name: "Other", exact: true });
    const strain = editor.getByRole("button", { name: "Strain / pulled" });
    const typePicker = editor.locator(".today-injury-edit-type");
    await expect(other).toBeHidden();
    await shot(page, `injury-edit-${width}-${appearance}.png`);
    await typePicker.locator(":scope > summary").click();
    await expect(editor.getByRole("button", { name: "Soreness", exact: true }).locator('svg[data-icon="activity"]')).toBeVisible();
    await expect(other.locator('svg[data-icon="ellipsis"]')).toBeVisible();
    await other.click();
    await expect(strain.locator('svg[data-icon="zap"]')).toHaveCSS("width", "18px");
    expect(await strain.evaluate(button => {
      const icon = button.querySelector("svg")!;
      const height = button.getBoundingClientRect().height;
      icon.style.display = "none";
      try { return button.getBoundingClientRect().height === height; }
      finally { icon.style.removeProperty("display"); }
    })).toBe(true);
    await expect(other).toHaveAttribute("aria-expanded", "true");
    await expect(other).not.toHaveAttribute("aria-pressed");
    await strain.click();
    await expect(typePicker.locator(":scope > summary")).toContainText("Strain / pulled");
    await expect(typePicker.locator(':scope > summary svg[data-icon="zap"]')).toBeVisible();
    await expect(typePicker.locator(":scope > summary")).toBeFocused();
    await expect(strain).toBeHidden();
    await page.keyboard.press("Escape");
    await expect(editor).toHaveCount(0);
    await page.keyboard.press("Escape");
    await expect(details).toHaveCount(0);
    await expect(trigger).toBeFocused();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    expect(errors).toEqual([]);
  });
}


for (const demo of [
  { key: "hip-impingement-90-90-hip-switches", mode: "slideshow" },
  { key: "groin-strain-supine-ball-squeeze", mode: "static" },
  { key: "hip-impingement-90-90-hip-switches", mode: "video" },
  { key: "unmapped-rehab", mode: "guide" },
] as const) {
  test(`rehab image media renders ${demo.mode} at 320px`, async ({ page, baseURL }) => {
    await page.setViewportSize({ width: 320, height: 740 });
    await page.emulateMedia({ reducedMotion: "reduce" });
    const { block } = await setup(page, baseURL!, "chest", demo.mode === "video" ? "AAAAAAAAAAA" : undefined,
      false, false, "dark", demo.key);
    await page.getByRole("button", { name: "Start rehab", exact: true }).click();
    const sheet = page.getByRole("dialog", { name: block.display_name, exact: true });
    const image = sheet.locator(".rehab-image-frame img");
    const playVideo = sheet.getByRole("button", { name: `Play ${block.display_name} demo` });
    if (demo.mode === "static" || demo.mode === "slideshow") {
      await expect(image).toHaveAttribute("src", `/rehab-demos/${demo.key}-1.webp`);
      await expect.poll(() => image.evaluate(element => (element as HTMLImageElement).naturalWidth)).toBe(960);
      if (demo.mode === "slideshow") {
        await sheet.getByRole("button", { name: "Show finish" }).click();
        await expect(image).toHaveAttribute("src", `/rehab-demos/${demo.key}-2.webp`);
        await sheet.getByRole("button", { name: "Play demo", exact: true }).click();
        await expect(image).toHaveAttribute("src", `/rehab-demos/${demo.key}-1.webp`);
        await sheet.getByRole("button", { name: "Pause demo" }).click();
      } else {
        await expect(sheet.getByRole("button", { name: "Show finish" })).toHaveCount(0);
      }
      await expect(playVideo).toHaveCount(0);
    } else {
      await expect(image).toHaveCount(0);
      await expect(playVideo).toHaveCount(demo.mode === "video" ? 1 : 0);
    }
    await expect(sheet.locator(".rehab-guide-how")).toBeVisible();
    expect(await sheet.evaluate(element => element.scrollWidth <= element.clientWidth)).toBe(true);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  });
}
