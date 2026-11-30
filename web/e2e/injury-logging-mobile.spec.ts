import { expect, test, type Page } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import { mkdirSync } from "node:fs";
import fixtures from "./fixtures/rehab-today.json";
import { isolateFromNetwork } from "./support";

test.use({ hasTouch: true });

async function setup(page: Page, baseURL: string, longNames = false) {
  await isolateFromNetwork(page, baseURL);
  const { view, profile } = structuredClone(fixtures.chest);
  if (longNames) {
    view.open_injuries[0].label = "Left shoulder instability";
    view.open_injuries.push({ ...view.open_injuries[0], id: "second-injury", label: "Left ankle sprain" });
    Object.assign(view.live_prescription.session.blocks[0], {
      display_name: "Shoulder instability protective guidance", is_loading: false,
      drill_snapshot: { rehab_stage: "calm", function: "recovery_downregulation", dose: {} },
    });
  }
  Object.assign(profile.profile, { private_trial_ack_at: "2026-10-05T12:00:00Z" });
  const now = new Date(`${view.today.training_day}T12:05:00Z`);
  await page.clock.setFixedTime(now);
  const key = `sb-${new URL(process.env.NEXT_PUBLIC_SUPABASE_URL ?? "https://stub.supabase.co").hostname.split(".")[0]}-auth-token`;
  await page.addInitScript(([key, value]) => localStorage.setItem(key, value), [key, JSON.stringify({
    access_token: "athlete-token", refresh_token: "fixture", token_type: "bearer", expires_at: now.getTime() / 1000 + 86400,
    user: { id: profile.profile.athlete_id, email: "fixture@example.com", aud: "authenticated", role: "authenticated", app_metadata: {}, user_metadata: {} },
  })]);
  const writes: Record<string, unknown>[] = [];
  await page.route("**/api/**", async route => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/me") return route.fulfill({ json: profile });
    if (path === "/api/today") return route.fulfill({ json: view });
    if (path === "/api/injury-note/preview") {
      const payload = route.request().postDataJSON();
      const { note } = payload;
      expect(payload).toEqual({ note });
      const suggestions = note === "my arse"
        ? [{ location: "glutes", side: "", detail: note, trigger: null, injury_type: null }]
        : note === "left ankle sprain"
          ? [{ location: "ankle", side: "left", detail: note, trigger: null, injury_type: "sprain" }]
          : note === "sprain"
            ? [{ location: "", side: "", detail: note, trigger: null, injury_type: "sprain" }]
            : note === "left biceps strain"
              ? [{ location: "biceps", side: "left", detail: note, trigger: null, injury_type: "strain" }]
              : note === "right quads strain"
                ? [{ location: "quads", side: "right", detail: note, trigger: null, injury_type: "strain" }]
                : note === "left lcl sprain"
                  ? [{ location: "knee", area: "lcl", side: "left", detail: note, trigger: null, injury_type: "sprain" }]
                  : [];
      return route.fulfill({ json: suggestions });
    }
    if (path === "/api/today/injury-checkin") {
      writes.push(route.request().postDataJSON());
      if (writes.length === 1) return route.fulfill({ status: 500, json: { detail: "Could not save test injury" } });
      return route.fulfill({ json: { open_injuries: view.open_injuries } });
    }
    if (path === `/api/plans/${view.active_plan.id}`) return route.fulfill({ json: {
      plan_id: view.active_plan.id, status: "ready", outputs: { structured_plan: { weeks: [{ week_index: 1, phase_label: "GPP",
        days: [{ date: view.today.training_day, weekday: "Mon", sessions: [view.live_prescription.session] }] }] } },
    } });
    return route.fulfill({ json: path === "/api/training/history" ? { sessions: [] } : path === "/api/plans" ? [] : {} });
  });
  const errors: string[] = [];
  page.on("pageerror", error => errors.push(error.message));
  await page.goto("/today");
  await expect(page).toHaveTitle(/UNLXCK/);
  const trigger = page.getByRole("button", { name: "+ Add another injury", exact: true });
  await trigger.click();
  const sheet = page.getByRole("dialog", { name: /^(Where is the injury\?|Add another injury)$/ });
  await expect(sheet).toBeVisible();
  return { sheet, trigger, writes, errors };
}

for (const width of [320, 390]) {
  test(`long rehab content stays within the session card at ${width}px`, async ({ page, baseURL }) => {
    await page.setViewportSize({ width, height: 844 });
    const { sheet } = await setup(page, baseURL!, true);
    await sheet.getByRole("button", { name: "Close", exact: true }).click();
    await expect(sheet).toHaveCount(0);
    const card = page.locator(".today-session-card");
    await card.scrollIntoViewIfNeeded();
    await expect(card).not.toContainText("Today's rehab");
    await expect(card).not.toContainText("No rehab exercises");
    const cardBox = (await card.boundingBox())!;
    for (const selector of [".today-injury-strip", ".ex-row", ".today-injury-guidance", ".today-injury-guidance button"]) {
      const items = card.locator(selector);
      expect(await items.count()).toBeGreaterThan(0);
      for (const item of await items.all()) {
        const box = (await item.boundingBox())!;
        expect(box.x).toBeGreaterThanOrEqual(cardBox.x - 1);
        expect(box.x + box.width).toBeLessThanOrEqual(cardBox.x + cardBox.width + 1);
      }
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await shot(page, `rehab-long-${width}`);
  });
}

async function shot(page: Page, name: string) {
  if (!process.env.INJURY_SCREENSHOTS) return;
  mkdirSync(process.env.INJURY_SCREENSHOTS, { recursive: true });
  await page.screenshot({ path: `${process.env.INJURY_SCREENSHOTS}/${name}.png`, animations: "disabled" });
}

test("sheet backdrop does not fade its text and injury rows have no tap flash", async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const { sheet } = await setup(page, baseURL!);
  const backdrop = page.locator(".injury-sheet-backdrop");
  expect(await backdrop.evaluate(el => getComputedStyle(el).opacity)).toBe("1");
  await sheet.getByRole("button", { name: "Close", exact: true }).click();
  await expect(sheet).toHaveCount(0);
  const summary = page.locator(".today-injury-summary-row").first();
  expect(await summary.evaluate(el => getComputedStyle(el).getPropertyValue("-webkit-tap-highlight-color"))).toBe("rgba(0, 0, 0, 0)");
  expect(await summary.evaluate(el => Boolean(el.closest(".today-injury-list")?.parentElement?.classList.contains("today-auto-height-inner")))).toBe(false);
  await summary.tap();
  const details = page.getByRole("dialog", { name: "Injury details", exact: true });
  await expect(details).toBeVisible();
  await details.getByRole("button", { name: "Close", exact: true }).tap();
  await expect(details).toHaveCount(0);
});

test("expanded decision evidence stays within the folded verdict", async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const { sheet } = await setup(page, baseURL!);
  await sheet.getByRole("button", { name: "Close", exact: true }).click();
  await expect(sheet).toHaveCount(0);
  const card = page.locator(".today-decision-banner[data-current-guidance]").first();
  const verdict = page.locator("details").filter({ has: page.locator("summary [data-verdict]") });
  if (await verdict.count() && await verdict.getAttribute("open") === null) await verdict.locator(":scope > summary").click();
  const disclosure = card.locator(".today-decision-disclosure");
  if (await disclosure.count() && await disclosure.getAttribute("open") === null) await disclosure.locator("summary").click();
  const evidence = card.locator(".today-decision-evidence");
  await expect(evidence).toBeVisible();
  const cardBox = (await card.boundingBox())!;
  const evidenceBox = (await evidence.boundingBox())!;
  expect(evidenceBox.x).toBeGreaterThanOrEqual(cardBox.x);
  expect(evidenceBox.x + evidenceBox.width).toBeLessThanOrEqual(cardBox.x + cardBox.width);
  await shot(page, "decision-evidence-390");
});

for (const [width, height] of [[320, 568], [375, 667], [390, 844], [430, 932], [1280, 800]]) {
  test(`injury location, impact, retry and dismissal at ${width}px`, async ({ page, baseURL }) => {
    await page.setViewportSize({ width, height });
    const { sheet, trigger, writes, errors } = await setup(page, baseURL!);
    await expect(sheet.getByRole("heading", { name: "Where is the injury?" })).toBeVisible();
    await expect(sheet.getByRole("button", { name: "Enter manually" })).toBeInViewport({ ratio: 1 });
    await expect(sheet.getByRole("group", { name: "Body view" })).toBeInViewport({ ratio: 1 });
    await expect(sheet.getByRole("group", { name: "Type", exact: true })).toHaveCount(0);
    await expect(sheet.getByRole("slider")).toHaveCount(0);
    await shot(page, `location-${width}`);
    const search = sheet.getByRole("searchbox", { name: "Search body area" });
    const shoulder = sheet.getByRole("button", { name: "Choose Left shoulder", exact: true });
    if (width === 1280) {
      await expect(shoulder).toHaveCount(0);
      await expect.poll(async () => {
        const bounds = (await sheet.boundingBox())!;
        return [bounds.x, bounds.y, bounds.width, bounds.height].map(Math.round);
      }).toEqual([0, 0, width, height]);
      const figure = (await sheet.getByRole("group", { name: "front body map for injury selection" }).boundingBox())!;
      expect(figure.y).toBeGreaterThanOrEqual(0);
      expect(figure.y + figure.height).toBeLessThanOrEqual(height);
      const views = (await sheet.getByRole("group", { name: "Body view" }).boundingBox())!;
      const anatomy = (await sheet.getByRole("group", { name: "Anatomy layer" }).boundingBox())!;
      const searchBounds = (await search.boundingBox())!;
      expect(views.x).toBeCloseTo(anatomy.x, 1);
      expect(views.width).toBeCloseTo(anatomy.width, 1);
      expect(views.height).toBeCloseTo(anatomy.height, 1);
      expect(views.y + views.height).toBeLessThanOrEqual(anatomy.y);
      expect(figure.y + figure.height).toBeLessThanOrEqual(searchBounds.y);
      await sheet.getByRole("button", { name: "Right", exact: true }).click();
      await expect(sheet.getByRole("group", { name: "right body map for injury selection" })).toBeVisible();
      await shot(page, "right-side-1280");
      await sheet.getByRole("button", { name: "Front", exact: true }).click();
      await expect(sheet.getByRole("group", { name: "front body map for injury selection" })).toBeVisible();
      await search.fill("left shoudler");
      await expect(shoulder).toHaveAttribute("aria-pressed", "false");
      expect((await shoulder.boundingBox())!.height).toBeGreaterThanOrEqual(44);
      await shoulder.tap();
      expect((await sheet.boundingBox())!.width).toBeLessThan(width);
    } else if (width === 390) {
      await expect(shoulder).toBeHidden();
      await search.fill("shoulder");
      await expect(sheet.getByRole("button", { name: "Choose Right shoulder", exact: true })).toBeVisible();
      await search.press("Enter");
      await expect(search).toBeVisible();
      await search.fill("left shoudler");
      expect((await shoulder.boundingBox())!.height).toBeGreaterThanOrEqual(44);
      await search.press("Enter");
    } else {
      await sheet.locator('[aria-label="Left shoulder"]:visible').first().tap();
    }
    await expect(sheet.locator(".body-map-panel")).toBeHidden();
    await expect(sheet.getByText("2. Describe the injury")).toBeVisible();
    const slider = sheet.getByRole("slider", { name: "Impact on training" });
    await expect(slider).toHaveAttribute("aria-valuetext", "Not set");
    await sheet.getByRole("button", { name: "Soreness", exact: true }).tap();
    await sheet.getByRole("button", { name: "Save injury", exact: true }).tap();
    await expect(sheet.getByRole("alert")).toContainText("affecting your training");
    expect(writes).toHaveLength(0);
    for (const [index, label] of ["Not limiting me", "Limiting me", "Can’t train normally"].entries()) {
      const box = await slider.boundingBox();
      await page.touchscreen.tap(box!.x + box!.width * (index + 0.5) / 3, box!.y + box!.height / 2);
      await expect(slider).toHaveAttribute("aria-valuetext", label);
    }
    await slider.focus();
    await page.keyboard.press("Home");
    await expect(slider).toHaveAttribute("aria-valuetext", "Not limiting me");
    await page.keyboard.press("ArrowRight");
    await expect(slider).toHaveAttribute("aria-valuetext", "Limiting me");
    await page.keyboard.press("End");
    await expect(slider).toHaveAttribute("aria-valuetext", "Can’t train normally");
    await sheet.getByRole("button", { name: "Change", exact: true }).click();
    await expect(sheet.getByRole("slider")).toHaveCount(0);
    await search.fill("shoulder");
    await expect(shoulder).toHaveAttribute("aria-pressed", "true");
    await expect(sheet.getByRole("button", { name: "Choose Right shoulder", exact: true })).toHaveAttribute("aria-pressed", "false");
    await expect(sheet.locator(".body-map-selected-area")).toHaveText("Left shoulder");
    await search.clear();
    await search.blur();
    await shot(page, `location-selected-${width}`);
    const keep = sheet.getByRole("button", { name: "Keep Left shoulder", exact: true });
    await keep.scrollIntoViewIfNeeded();
    await expect(keep).toBeInViewport();
    expect((await keep.boundingBox())!.height).toBeGreaterThanOrEqual(47);
    await keep.click();
    await expect(slider).toHaveAttribute("aria-valuetext", "Can’t train normally");
    await expect(sheet.getByRole("button", { name: "Soreness", exact: true })).toHaveAttribute("aria-pressed", "true");
    await expect(sheet.locator(".today-injury-detail")).toHaveCount(0);
    for (const label of await sheet.locator(".level-slider-segment").all()) {
      expect(await label.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true);
      expect(await label.evaluate(el => getComputedStyle(el).whiteSpace)).toBe("nowrap");
    }
    expect((await new AxeBuilder({ page }).include(".today-injury-add-sheet").withRules([
      "aria-allowed-attr", "aria-input-field-name", "aria-required-attr", "aria-valid-attr-value", "label", "nested-interactive",
    ]).analyze()).violations).toEqual([]);
    await shot(page, `describe-${width}`);
    await sheet.getByRole("button", { name: "Save injury", exact: true }).click();
    await expect(page.getByText("Could not save test injury", { exact: true })).toBeVisible();
    await expect(slider).toHaveAttribute("aria-valuetext", "Can’t train normally");
    await sheet.getByRole("button", { name: "Save injury", exact: true }).click();
    await expect(sheet).toHaveCount(0);
    expect(writes[1]).toEqual({ injuries: [{ body_area: "Left shoulder", description: "soreness [training_impact:cant_train]", severity: "severe", status: "ongoing" }] });
    await trigger.click();
    await expect(sheet.getByRole("slider")).toHaveCount(0);
    await page.keyboard.press("Escape");
    await expect(sheet).toHaveCount(0);
    await expect(trigger).toBeFocused();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    expect(errors).toEqual([]);
  });
}

test("iPhone safe areas, scrolling and visual keyboard viewport keep header reachable", async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const cdp = await page.context().newCDPSession(page);
  await cdp.send("Emulation.setSafeAreaInsetsOverride", { insets: { top: 47, bottom: 34, left: 0, right: 0 } });
  const { sheet } = await setup(page, baseURL!);
  const close = sheet.getByRole("button", { name: "Close", exact: true });
  expect((await sheet.boundingBox())!.y).toBeGreaterThanOrEqual(47);
  await sheet.locator("form").evaluate(el => { el.scrollTop = el.scrollHeight; });
  await expect(close).toBeInViewport({ ratio: 1 });
  await shot(page, "iphone-scrolled-map");
  await sheet.getByRole("button", { name: "Enter manually", exact: true }).click();
  await sheet.getByRole("textbox", { name: "Affected area" }).fill("my arse");
  await sheet.getByRole("button", { name: "Find matching area" }).click();
  await expect(sheet.locator(".today-injury-selection")).toContainText("Glutes");
  await expect(sheet.getByRole("button", { name: "Use glutes" })).toHaveCount(0);
  await sheet.getByRole("button", { name: "+ Add note (optional)", exact: true }).click();
  await sheet.getByRole("textbox", { name: "Note (optional)" }).fill("Only after running");
  // A keyboard-sized visual viewport plus browser panning, independent of the
  // layout viewport. Real iOS soft-keyboard behavior still needs device QA.
  await page.evaluate(() => {
    const viewport = window.visualViewport!;
    Object.defineProperty(viewport, "height", { configurable: true, value: 400 });
    Object.defineProperty(viewport, "offsetTop", { configurable: true, value: 80 });
    viewport.dispatchEvent(new Event("resize"));
    viewport.dispatchEvent(new Event("scroll"));
  });
  const box = (await sheet.boundingBox())!;
  expect(box.y).toBeGreaterThanOrEqual(127);
  expect(box.y + box.height).toBeLessThanOrEqual(446);
  await sheet.getByRole("button", { name: "Save injury", exact: true }).scrollIntoViewIfNeeded();
  await expect(close).toBeInViewport({ ratio: 1 });
  await expect(sheet.getByRole("button", { name: "Save injury", exact: true })).toBeInViewport({ ratio: 1 });
  await shot(page, "iphone-keyboard-viewport");
  await close.click();
  await expect(sheet).toHaveCount(0);
  expect(await page.locator("body").evaluate(el => el.style.position)).not.toBe("fixed");
});

test("swiping through anatomical views preserves the selected side and a tap confirms the region", async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const { sheet } = await setup(page, baseURL!);
  const map = sheet.locator(".body-map-svg-wrap > svg");
  await map.scrollIntoViewIfNeeded();
  const touch = await page.context().newCDPSession(page);
  for (const view of ["Left", "Back", "Right", "Front"]) {
    const box = (await map.boundingBox())!;
    const x = box.x + box.width / 2, y = box.y + box.height / 2;
    if (view === "Left") {
      await touch.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [{ x, y }] });
      await touch.send("Input.dispatchTouchEvent", { type: "touchMove", touchPoints: [{ x: x - 70, y }] });
      await touch.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
    } else {
      await page.mouse.move(x, y);
      await page.mouse.down();
      await page.mouse.move(x - 70, y, { steps: 8 });
      await page.mouse.up();
    }
    await expect(sheet.getByRole("button", { name: view, exact: true })).toHaveAttribute("aria-pressed", "true");
    await expect(map).toBeVisible();
  }
  await sheet.getByRole("button", { name: "Right", exact: true }).click();
  await sheet.getByRole("button", { name: "Joints & bones" }).click();
  await shot(page, "right-side-390");
  await map.getByRole("button", { name: "Right hip", exact: true }).tap();
  await expect(sheet.locator(".today-injury-selection")).toContainText("Right hip");
  await expect(sheet.locator(".today-injury-selection .anatomy-highlight")).toHaveCount(1);
});


for (const note of ["left ankle sprain", "sprain"]) {
  test(`recognised injury uses existing region and type controls: ${note}`, async ({ page, baseURL }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    const { sheet, writes } = await setup(page, baseURL!);
    await sheet.getByRole("button", { name: "Enter manually", exact: true }).click();
    await sheet.getByRole("textbox", { name: "Affected area" }).fill(note);
    await sheet.getByRole("button", { name: "Find matching area" }).click();
    if (note === "sprain") {
      const map = sheet.locator(".body-map-svg-wrap > svg");
      await expect(map).toBeVisible();
      await sheet.getByRole("button", { name: "Joints & bones" }).click();
      await map.getByRole("button", { name: "Left ankle", exact: true }).click();
    }
    await expect(sheet.locator(".today-injury-selection")).toContainText("Left ankle");
    await expect(sheet.locator(".today-injury-selection .anatomy-highlight")).toHaveCount(1);
    await expect(sheet.getByRole("button", { name: "Sprain / rolled", exact: true })).toHaveAttribute("aria-pressed", "true");
    await expect(sheet.getByRole("button", { name: "Save injury", exact: true })).toBeVisible();
    expect(writes).toHaveLength(0);
  });
}


for (const [note, area] of [["left biceps strain", "Left bicep"], ["right quads strain", "Right quad"]]) {
  test(`recognised canonical alias highlights existing body-map zone: ${note}`, async ({ page, baseURL }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    const { sheet } = await setup(page, baseURL!);
    await sheet.getByRole("button", { name: "Enter manually", exact: true }).click();
    await sheet.getByRole("textbox", { name: "Affected area" }).fill(note);
    await sheet.getByRole("button", { name: "Find matching area" }).click();
    await expect(sheet.locator(".today-injury-selection")).toContainText(area);
    await expect(sheet.locator(".today-injury-selection .anatomy-highlight")).toHaveCount(1);
    await expect(sheet.getByRole("button", { name: "Strain / pulled", exact: true })).toHaveAttribute("aria-pressed", "true");
  });
}


test("recognised ligament keeps its precise name and highlights its parent region", async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const { sheet } = await setup(page, baseURL!);
  await sheet.getByRole("button", { name: "Enter manually", exact: true }).click();
  await sheet.getByRole("textbox", { name: "Affected area" }).fill("left lcl sprain");
  await sheet.getByRole("button", { name: "Find matching area" }).click();
  await expect(sheet.locator(".today-injury-selection")).toContainText("Left LCL");
  await expect(sheet.locator(".today-injury-selection .anatomy-highlight")).toHaveCount(1);
  await expect(sheet.getByRole("button", { name: "Sprain / rolled", exact: true })).toHaveAttribute("aria-pressed", "true");
});
