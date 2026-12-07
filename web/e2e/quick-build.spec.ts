import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Locator, type Page } from "@playwright/test";
import { isolateFromNetwork } from "./support";

async function setup(page: Page, baseURL: string) {
  await isolateFromNetwork(page, baseURL);
  const storageKey = `sb-${new URL(process.env.NEXT_PUBLIC_SUPABASE_URL ?? "https://stub.supabase.co").hostname.split(".")[0]}-auth-token`;
  await page.addInitScript(([key, value]) => localStorage.setItem(key, value), [storageKey, JSON.stringify({
    access_token: "quick-build-test-token", refresh_token: "fixture", token_type: "bearer",
    expires_at: Math.floor(Date.now() / 1000) + 86400,
    user: { id: "athlete-1", email: "fighter@example.com", aud: "authenticated", role: "authenticated", app_metadata: {}, user_metadata: {} },
  })]);
  const writes: Record<string, unknown>[] = [];
  await page.route("**/api/**", async route => {
    const endpoint = new URL(route.request().url()).pathname;
    if (endpoint === "/api/onboarding/draft") writes.push(route.request().postDataJSON());
    await route.fulfill({ json: endpoint === "/api/me" ? {
      profile: { athlete_id: "athlete-1", full_name: "Alex", role: "athlete", access_status: "approved",
        technical_style: ["boxing"], tactical_style: [], athlete_timezone: "Europe/London", athlete_locale: "en",
        appearance_mode: "dark", nutrition_profile: {}, date_of_birth: "1995-01-01", meets_minimum_age: true,
        is_minor: false, terms_accepted: true, health_consent_granted: true },
      plan_count: 0, latest_plan: null, latest_intake: null, username_rate_limit: {},
    } : { notifications: [], unread_count: 0 } });
  });
  page.on("dialog", dialog => dialog.accept());
  await page.goto("/quick-build");
  await expect(page.getByRole("heading", { name: "Quick Build", exact: true })).toBeVisible();
  return writes;
}

test("Quick Build jumps to sections and focuses the first missing answer", async ({ page, baseURL }) => {
  const writes = await setup(page, baseURL!);
  const progress = page.getByRole("navigation", { name: "Quick Build sections" });
  const goals = page.getByRole("heading", { name: "Goals and weak areas" });
  await progress.getByRole("button", { name: /^Goals/ }).focus();
  await page.keyboard.press("Enter");
  await expect(goals).toBeFocused();

  const generate = page.getByRole("button", { name: "Generate Plan", exact: true });
  await generate.click();
  await expect(page.getByLabel("Fight date", { exact: true })).toBeFocused();
  await expect(page.getByText("Add a fight date or choose open camp.")).toBeVisible();
  expect(writes).toHaveLength(0);

  await page.getByRole("checkbox", { name: /No scheduled fight/ }).check();
  await generate.click();
  await expect(page.getByRole("group", { name: "Days you’re available to train" })).toBeFocused();
  await expectStableSparringCards(page, page.getByRole("group", { name: "Days you’re available to train" }));
  await page.getByRole("button", { name: /^Balanced camp/ }).click();
  await expect(progress.getByText("4 of 4 complete")).toBeVisible();
});

test("Athletes can switch builds and edit equipment in Camp Setup", async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await setup(page, baseURL!);
  await page.getByRole("link", { name: "Use Camp Setup", exact: true }).click();
  await expect(page).toHaveURL(/\/onboarding$/);
  await expect(page.getByRole("heading", { name: "Camp Setup", exact: true })).toBeVisible();
  const name = page.getByRole("textbox", { name: "Full name" });
  await expect(name).toHaveValue("Alex");
  await expect(name).toBeInViewport({ ratio: 1 });
  await expect(page.getByText("How Unlxck works", { exact: true })).toHaveCount(0);
  await page.getByRole("button", { name: /Profile Step 1 of 6 All steps/ }).click();
  await expect(page.getByRole("button", { name: /Fight Context, step 2/ })).toBeVisible();
  await page.getByRole("button", { name: "Continue", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Camp timing and load" })).toBeVisible();
  await page.getByRole("checkbox", { name: "No scheduled fight yet" }).check();
  await page.getByLabel("Training days per week", { exact: true }).fill("4");
  await page.getByRole("button", { name: "Continue", exact: true }).click();
  const availability = page.getByRole("group", { name: "Training Availability", exact: true });
  await expectStableSparringCards(page, availability);
  await expectAlignedEquipment(page);
  for (const day of ["Monday", "Tuesday", "Wednesday", "Thursday"]) {
    await availability.getByRole("checkbox", { name: day, exact: true }).check();
  }
  await expectCheckboxSpacing(availability);
  await page.getByRole("button", { name: /All steps/ }).click();
  await page.getByRole("button", { name: /Review, step 6/ }).click();
  const profile = page.locator(".onboarding-profile-review");
  await expect(profile.getByRole("heading", { name: "Athlete profile", exact: true })).toBeVisible();
  const positions = await profile.locator(".review-detail-row").evaluateAll((rows) =>
    rows.slice(0, 4).map((row) => {
      const { x, y } = row.getBoundingClientRect();
      return { x, y };
    }),
  );
  expect(positions[1].x).toBeGreaterThan(positions[0].x);
  expect(positions[1].y).toBe(positions[0].y);
  expect(positions[2].x).toBe(positions[0].x);
  expect(positions[2].y).toBeGreaterThan(positions[0].y);
  await page.getByRole("link", { name: "Use Quick Build", exact: true }).click();
  await expect(page).toHaveURL(/\/quick-build$/);
  await expect(page.getByRole("heading", { name: "Quick Build", exact: true })).toBeVisible();
});

async function expectStableSparringCards(page: Page, availability: Locator) {
  const monday = availability.getByRole("checkbox", { name: "Monday", exact: true });
  const sparring = page.getByRole("group", { name: "Hard sparring days", exact: true });
  const info = sparring.getByRole("button", { name: "Why Monday is unavailable" });
  const positions = () => sparring.locator(".checkbox-card").evaluateAll((cards) => cards.map((card) => {
    const { x, y, width, height } = card.getBoundingClientRect();
    const grid = card.parentElement!.getBoundingClientRect();
    return [Math.round(x - grid.x), Math.round(y - grid.y), Math.round(width), Math.round(height)];
  }));

  await expect(info).toBeVisible();
  await expectCheckboxSpacing(sparring);
  const spacing = await info.evaluate((button) => {
    const card = button.closest(".checkbox-card")!;
    const label = card.querySelector(".checkbox-card-title")!.getBoundingClientRect();
    const icon = button.getBoundingClientRect();
    return { gap: icon.left - label.right, inset: card.getBoundingClientRect().right - icon.right };
  });
  expect(spacing.gap).toBeCloseTo(6, 0);
  expect(spacing.inset).toBeGreaterThanOrEqual(8);
  const before = await positions();
  expect(before).toHaveLength(7);
  expect(new Set(before.map(([, , width, height]) => `${width}×${height}`)).size).toBe(1);
  await monday.check();
  await expect(info).toHaveCount(0);
  expect(await positions()).toEqual(before);
  await monday.uncheck();
  await expect(info).toBeVisible();
  expect(await positions()).toEqual(before);
}

async function expectCheckboxSpacing(group: Locator) {
  const gaps = await group.locator(".checkbox-card").evaluateAll((cards) => cards.map((card) => {
    const input = card.querySelector("input")!;
    const title = card.querySelector(".checkbox-card-title")!;
    return {
      padding: getComputedStyle(input).paddingInlineStart,
      width: input.getBoundingClientRect().width,
      gap: title.getBoundingClientRect().left - input.getBoundingClientRect().right,
    };
  }));
  expect(gaps).toHaveLength(7);
  for (const { padding, width, gap } of gaps) {
    expect(padding).toBe("0px");
    expect(width).toBe(20);
    expect(gap).toBeGreaterThanOrEqual(6);
  }
}

async function expectAlignedEquipment(page: Page) {
  const equipment = page.getByRole("group", { name: "Equipment access" });
  const short = equipment.getByRole("checkbox", { name: "Log", exact: true });
  const long = equipment.getByRole("checkbox", { name: "45° Back-Extension Bench", exact: true });
  await expect(short).toBeVisible();
  const cardSize = (option: Locator) => option.evaluate((input) => {
    const { width, height } = input.closest("label")!.getBoundingClientRect();
    return [Math.round(width), Math.round(height)];
  });
  expect(await cardSize(short)).toEqual(await cardSize(long));
  const wasChecked = await short.isChecked();
  await short.setChecked(!wasChecked);
  await short.setChecked(wasChecked);
}

async function expectFits(page: Page, width: number) {
  // iOS expands innerWidth along with the layout viewport when content is too
  // wide. Compare to the requested device width, not just innerWidth.
  const sizes = await page.evaluate(() => ({
    viewport: window.innerWidth, document: document.documentElement.scrollWidth,
    form: document.querySelector(".quick-build-form")!.getBoundingClientRect().width,
  }));
  expect(sizes.viewport).toBeLessThanOrEqual(width);
  expect(sizes.document).toBeLessThanOrEqual(width);
  expect(sizes.form).toBeLessThanOrEqual(width);
}

for (const width of [320, 390, 430, 1280]) {
  test(`Quick Build presets keep their layout and selections at ${width}px`, async ({ browser, baseURL }) => {
    const context = await browser.newContext({ viewport: { width, height: 844 }, isMobile: width < 720, hasTouch: width < 720 });
    const page = await context.newPage();
    const errors: string[] = [];
    page.on("pageerror", error => errors.push(error.message));
    try {
      const writes = await setup(page, baseURL!);
      await expect(page.locator("#qb-weekly-frequency")).toHaveText("Choose training days first");
      await expect(page.locator("#qb-weekly-frequency")).toBeDisabled();
      await expectFits(page, width);
      for (const [name, frequency, equipment] of [
        ["Power build", "5", "Full equipment access"], ["Balanced camp", "4", "Basic gym"],
        ["Speed camp", "4", "Basic gym"], ["Home control", "3", "Home kit"],
      ]) {
        const starter = page.getByRole("button", { name: new RegExp(`^${name}`) });
        await starter.click();
        await expect(starter).toHaveAttribute("aria-pressed", "true");
        await expect(page.locator("#qb-weekly-frequency")).toHaveText(frequency);
        await expect(page.locator("#qb-equipment-preset")).toContainText(equipment);
        await expectFits(page, width);
      }
      // Clearing a starter clears the schedule and no longer displays a stale count.
      await page.getByRole("button", { name: /^Home control/ }).click();
      await expect(page.locator("#qb-weekly-frequency")).toHaveText("Choose training days first");
      await page.getByRole("button", { name: /^Power build/ }).click();
      // Exercise each picker, including full descriptions in the mobile sheet.
      for (const [id, option, selected] of [
        ["qb-training-preset", /^3 days/, /3 days/],
        ["qb-equipment-preset", /^Home kit/, /Home kit/],
        ["qb-equipment-preset", /^Full equipment access/, /Full equipment access/],
        ["qb-focus-preset", /^Gas tank/, /Gas tank/],
      ]) {
        await page.locator(`#${id}`).click();
        await expectFits(page, width);
        if (width >= 720) await expect(page.locator(".custom-select-menu")).toBeInViewport({ ratio: 0.99 });
        await page.getByRole("option", { name: option as RegExp }).click();
        await expect(page.getByRole("listbox")).toHaveCount(0);
        await expect(page.locator(`#${id}`)).toContainText(selected as RegExp);
        await expect(page.locator(`#${id}`)).toBeFocused();
        await expectFits(page, width);
        await expect.poll(() => page.evaluate(() => document.body.style.position)).toBe("");
      }
      await page.getByRole("button", { name: /^Power build/ }).click();
      await expectCheckboxSpacing(page.getByRole("group", { name: "Days you’re available to train" }));
      await page.getByRole("checkbox", { name: /No scheduled fight/ }).check();
      await page.locator(".quick-build-equipment-details summary").click();
      await expectAlignedEquipment(page);
      await expectFits(page, width);
      await page.locator("#qb-injuries").fill("Sometimes my left knee hurts");
      const impact = page.getByRole("group", { name: "How much is it affecting you?" });
      await expect(impact.getByRole("button")).toHaveCount(3);
      await impact.getByRole("button", { name: "Not limiting me", exact: true }).click();
      await expect(impact.getByRole("button", { name: "Not limiting me", exact: true })).toHaveAttribute("aria-pressed", "true");
      await impact.getByRole("button", { name: "Limiting me", exact: true }).focus();
      await page.keyboard.press("Space");
      await expect(impact.getByRole("button", { name: "Limiting me", exact: true })).toHaveAttribute("aria-pressed", "true");
      await impact.getByRole("button", { name: "Not limiting me", exact: true }).click();
      const accessibility = await new AxeBuilder({ page }).include(".injury-severity-chips").analyze();
      expect(accessibility.violations).toEqual([]);
      await impact.screenshot({ path: `/tmp/quick-build-impact-${width}.png` });
      await expectFits(page, width);
      await page.screenshot({ path: `/tmp/quick-build-${width}.png`, fullPage: true });
      await page.getByRole("button", { name: "Generate Plan", exact: true }).click();
      await expect(page).toHaveURL(/\/generate$/);
      expect(writes).toHaveLength(1);
      expect(writes[0].onboarding_draft).toMatchObject({ plan_source: "quick_build", equipment_preset: "full_gym", training_preset: "five_days", focus_preset: "explosive_power", weekly_training_frequency: 5 });
      expect(writes[0].onboarding_draft).toMatchObject({ injuries: "Sometimes my left knee hurts [training_impact:not_limiting]" });
      expect(errors).toEqual([]);
    } finally {
      await context.close();
    }
  });
}
