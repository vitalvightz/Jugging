import { expect, test, type Page } from "@playwright/test";
import { isolateFromNetwork } from "./support";
import { mockAthlete, screens } from "./request-journeys";

const CATEGORIES = ["range_management", "range_management", "range_management", "pace_management", "pace_management", "pace_management", "counter_timing"];
const questions = CATEGORIES.map((category, i) => ({
  key: `boxing.distance_striker.00${i + 1}`,
  title: `Read number ${i + 1}`,
  question: `Question ${i + 1}: where do you reset after scoring?`,
  options: [`Wrong ${i + 1}`, `Right ${i + 1}`, `Also wrong ${i + 1}`],
  correct_index: 1,
  explanation: `Explanation ${i + 1}.`,
  takeaway: `Takeaway ${i + 1}.`,
  category,
  difficulty: "foundational",
}));

async function answer(page: Page, n: number, right: boolean) {
  await expect(page.getByRole("heading", { name: `Read number ${n}` })).toBeVisible();
  await page.getByRole("button", { name: `${right ? "Right" : "Wrong"} ${n}`, exact: true }).click();
  await page.getByRole("button", { name: "Lxck in answer" }).click();
}

// Each run is shuffled from a random seed. The first run starts from this
// stored seed, which keeps the 7 questions in bank order so the journey can
// answer them by number; Run it back then draws a real random seed.
const IN_ORDER_SEED = 11563;

async function setup(page: Page, baseURL: string) {
  await isolateFromNetwork(page, baseURL);
  await page.addInitScript(seed => {
    const key = "unlxck:fight-iq-practice:v1:seed:athlete-1";
    if (localStorage.getItem(key) === null) localStorage.setItem(key, String(seed));
  }, IN_ORDER_SEED);
  const storageKey = `sb-${new URL(process.env.NEXT_PUBLIC_SUPABASE_URL ?? "https://stub.supabase.co").hostname.split(".")[0]}-auth-token`;
  await page.addInitScript(([key, value]) => localStorage.setItem(key, value), [storageKey, JSON.stringify({
    access_token: "fight-iq-token", refresh_token: "test-refresh", token_type: "bearer",
    expires_in: 86400, expires_at: Math.floor(Date.now() / 1000) + 86400,
    user: { id: "athlete-1", email: "fighter@example.com", aud: "authenticated", role: "authenticated", app_metadata: {}, user_metadata: {} },
  })]);
  await page.route("**/api/**", async route => {
    const endpoint = new URL(route.request().url()).pathname;
    const json = (body: unknown, status = 200) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
    if (endpoint === "/api/me") {
      return json({ profile: { starting_path: "tracking_first", athlete_id: "athlete-1", email: "fighter@example.com", full_name: "Alex", role: "athlete", access_status: "approved",
        technical_style: ["boxing"], tactical_style: [], stance: "orthodox", professional_status: "amateur", record: "",
        athlete_timezone: "Europe/London", athlete_locale: "en", appearance_mode: "dark", nutrition_profile: {},
        date_of_birth: "1995-01-01", meets_minimum_age: true, is_minor: false, terms_accepted: true, health_consent_granted: true },
      plan_count: 0, latest_plan: null, latest_intake: null, username_rate_limit: {} });
    }
    if (endpoint === "/api/fight-iq") return json({ scope: "style", questions });
    return json({});
  });
}

test("five questions make a set that ends on its own results screen", async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  // Count long audio clips started: the round bell is one, the unlock blip is not.
  await page.addInitScript(() => {
    const start = AudioBufferSourceNode.prototype.start;
    AudioBufferSourceNode.prototype.start = function (...args: Parameters<AudioBufferSourceNode["start"]>) {
      if ((this.buffer?.duration ?? 0) > 0.5) (window as unknown as { bells: number }).bells = ((window as unknown as { bells?: number }).bells ?? 0) + 1;
      return start.apply(this, args);
    };
  });
  await setup(page, baseURL!);
  await page.goto("/fight-iq");
  const dialog = page.getByRole("dialog", { name: "Fight IQ" });
  await expect(dialog.getByText("Today's set · 1 of 5")).toBeVisible();
  // Full screen: no app tab bar or header while answering.
  // The topmost element where the tab bar sits belongs to Fight IQ, not the bar.
  const coveredByFightIQ = () => page.evaluate(() => {
    const atBottom = document.elementFromPoint(window.innerWidth / 2, window.innerHeight - 20);
    return Boolean(atBottom?.closest('[role="dialog"]')) && !atBottom?.closest(".mobile-tab-bar");
  });
  await expect.poll(coveredByFightIQ).toBe(true);
  const markers = dialog.getByRole("list", { name: "Set progress" }).getByRole("listitem");
  await expect(markers).toHaveCount(5);
  await expect(markers.nth(0)).toHaveAttribute("data-state", "current");
  await page.screenshot({ path: test.info().outputPath("fight-iq-question.png") });

  const lines: string[] = [];
  for (const n of [1, 2, 3]) {
    await answer(page, n, true);
    lines.push(await dialog.getByRole("heading", { level: 1 }).innerText());
    if (n === 1) {
      // The result heading takes focus for screen readers, without a focus ring.
      const verdict = dialog.getByRole("heading", { level: 1 });
      await expect(verdict).toBeFocused();
      expect(await verdict.evaluate(el => getComputedStyle(el).outlineStyle)).toBe("none");
      // The emblem idles in place: the frame light and the sights keep running.
      expect(await dialog.locator("svg[data-outcome] path").nth(1).evaluate(el => getComputedStyle(el).animationName)).toMatch(/frame-scan$/);
    }
    await expect(markers.nth(n - 1)).toHaveAttribute("data-state", "correct");
    await page.getByRole("button", { name: "Next" }).click();
  }
  // Each correct answer in the set gets its own line.
  expect(new Set(lines).size).toBe(3);
  // Resumes mid-set after a reload, markers intact.
  await page.reload();
  await expect(markers.nth(2)).toHaveAttribute("data-state", "correct");
  await answer(page, 4, false);
  await expect(markers.nth(3)).toHaveAttribute("data-state", "incorrect");
  await page.getByRole("button", { name: "Next" }).click();
  await answer(page, 5, false);
  await page.screenshot({ path: test.info().outputPath("fight-iq-answer.png") });
  await page.getByRole("button", { name: "See your results" }).click();

  // The set's own results: accuracy, the five markers, one thing to train.
  await expect(dialog.getByRole("heading", { name: "60%" })).toBeVisible();
  await expect(dialog.getByRole("heading", { name: "60%" })).toBeFocused();
  // The score counts up and lands on the final value with the round bell.
  await expect(dialog.getByRole("heading", { name: "60%" })).toHaveText("60%");
  await expect.poll(() => page.evaluate(() => (window as unknown as { bells?: number }).bells ?? 0)).toBeGreaterThan(0);
  await expect(dialog.getByText("Today's set complete")).toBeVisible();
  await expect(dialog.getByText("3 of 5 correct")).toBeVisible();
  await expect(markers.nth(4)).toHaveAttribute("data-state", "incorrect");
  await expect(dialog.getByRole("heading", { name: "Take into training" }).locator("xpath=following-sibling::p[1]")).toHaveText("Takeaway 4.");
  await expect(dialog.getByRole("heading", { name: "Work on" }).locator("xpath=following-sibling::p[1]")).toHaveText("Pace management");
  await page.waitForTimeout(1200);
  await page.screenshot({ path: test.info().outputPath("fight-iq-set-results.png") });

  // Coming back the same day opens on the results until they move on.
  await page.reload();
  await expect(dialog.getByRole("heading", { name: "60%" })).toBeVisible();
  await page.getByRole("button", { name: "Bonus set" }).click();
  await expect(dialog.getByText("Bonus set · 1 of 5")).toBeVisible();
  await expect(markers.nth(0)).toHaveAttribute("data-state", "current");
  // Moving on is remembered: a reload stays on the question.
  await page.reload();
  await expect(dialog.getByText("Bonus set · 1 of 5")).toBeVisible();
  await answer(page, 6, true);
  await page.getByRole("button", { name: "Next" }).click();
  await answer(page, 7, true);
  await page.getByRole("button", { name: "See results" }).click();
  await expect(dialog.getByText("5 of 7 correct")).toBeVisible();
  await expect(dialog.getByRole("heading", { name: "Run complete" })).toBeVisible();

  // A second run reports the change against the first.
  await page.getByRole("button", { name: "Run it back" }).click();
  // A new run is reshuffled, so answer whichever question is showing.
  const replayOrder: number[] = [];
  for (const n of [1, 2, 3, 4, 5, 6, 7]) {
    const shown = Number((await dialog.getByRole("heading", { name: /^Read number \d$/ }).innerText()).at(-1));
    replayOrder.push(shown);
    await answer(page, shown, true);
    if (n === 3) { // the 10th answer today closes a set
      await page.getByRole("button", { name: "See your results" }).click();
      await expect(dialog.getByText("Bonus set complete")).toBeVisible();
      await page.getByRole("button", { name: "Another set" }).click();
    } else {
      await page.getByRole("button", { name: n === 7 ? "See results" : "Next" }).click();
    }
  }
  // Every question once, in a new order (identical by chance only 1 in 5,040).
  expect([...replayOrder].sort()).toEqual([1, 2, 3, 4, 5, 6, 7]);
  expect(replayOrder).not.toEqual([1, 2, 3, 4, 5, 6, 7]);
  await expect(dialog.getByText("7 of 7 correct")).toBeVisible();
  await expect(dialog.getByRole("heading", { name: "Up 2 on your last run." })).toBeVisible();

  // Leaving goes back to Home.
  await page.getByRole("button", { name: "Back to Home" }).click();
  await expect(page).toHaveURL(/\/$/);
});

test("a heartbeat plays while the question waits and stops on lock-in", async ({ page, baseURL }) => {
  await page.addInitScript(() => {
    const start = OscillatorNode.prototype.start;
    OscillatorNode.prototype.start = function (when) {
      (window as unknown as { notes: number[] }).notes ??= [];
      (window as unknown as { notes: number[] }).notes.push(Math.round(this.frequency.value));
      start.call(this, when);
    };
  });
  await setup(page, baseURL!);
  await page.goto("/fight-iq");
  await expect(page.getByText("Today's set · 1 of 5")).toBeVisible();
  const beats = () => page.evaluate(() => ((window as unknown as { notes?: number[] }).notes ?? []).filter(hz => hz === 62).length);
  await expect.poll(beats, { timeout: 4000 }).toBeGreaterThan(1);
  await answer(page, 1, true);
  const afterLockIn = await beats();
  await page.waitForTimeout(2000);
  expect(await beats()).toBe(afterLockIn);
});

test("phones reach Fight IQ from Home, since they have no sidebar", async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await mockAthlete(page, baseURL!);
  await page.goto("/");
  await expect(screens.homeReady(page)).toBeVisible();
  const link = page.getByRole("link", { name: /Fight IQ: make smarter calls in the ring/ });
  await expect(link).toBeVisible();
  await link.scrollIntoViewIfNeeded();
  await page.waitForTimeout(800);
  await page.screenshot({ path: test.info().outputPath("home-fight-iq.png") });
  await expect(link).toHaveAttribute("href", "/fight-iq");
});

