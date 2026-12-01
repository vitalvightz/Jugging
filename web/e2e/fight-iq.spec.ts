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
}

async function setup(page: Page, baseURL: string) {
  await isolateFromNetwork(page, baseURL);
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

test("five questions make today's set, then a summary by area", async ({ page, baseURL }) => {
  await setup(page, baseURL!);
  await page.goto("/fight-iq");
  await expect(page.getByText("Today's set · 1 of 5")).toBeVisible();
  await expect(page.locator('a[href="/fight-iq"]').first()).toBeAttached();

  for (const n of [1, 2, 3]) {
    await answer(page, n, true);
    await page.getByRole("button", { name: "Next" }).click();
  }
  // Resumes mid-set after a reload.
  await page.reload();
  await answer(page, 4, false);
  await page.getByRole("button", { name: "Next" }).click();
  await answer(page, 5, false);
  await expect(page.getByRole("heading", { name: "Read. Adapt." })).toBeVisible();
  await page.getByRole("button", { name: "Finish set" }).click();

  await expect(page.getByRole("heading", { name: "Done for today" })).toBeVisible();
  // Focus moves to the summary, as it does to a question's result.
  await expect(page.getByRole("heading", { name: "Done for today" })).toBeFocused();
  await expect(page.getByText("3 of 5 correct")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Best" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Best" }).locator("xpath=following-sibling::p[1]")).toHaveText("Range management");
  await expect(page.getByRole("heading", { name: "Work on" }).locator("xpath=following-sibling::p[1]")).toHaveText("Pace management");
  const areas = page.getByRole("list", { name: "Accuracy by area" });
  await expect(areas.getByRole("listitem").first()).toContainText("Range management");
  await expect(areas.getByRole("listitem").first()).toContainText("3 of 3");
  await page.waitForTimeout(600);
  await page.screenshot({ path: test.info().outputPath("fight-iq-set-done.png"), fullPage: true });

  // Coming back the same day opens on the summary.
  await page.reload();
  await expect(page.getByRole("heading", { name: "Done for today" })).toBeVisible();
  await page.getByRole("button", { name: "Keep going" }).click();
  await expect(page.getByText("Bonus set · 1 of 5")).toBeVisible();
  // Keep going is remembered: a reload stays on the question.
  await page.reload();
  await expect(page.getByText("Bonus set · 1 of 5")).toBeVisible();
  await answer(page, 6, true);
  await page.getByRole("button", { name: "Next" }).click();
  await answer(page, 7, true);
  await page.getByRole("button", { name: "See results" }).click();
  await expect(page.getByText("5 of 7 correct")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Run complete" })).toBeVisible();
  await expect(page.getByText(/last run/)).toHaveCount(0);

  // A second run reports the change against the first.
  await page.getByRole("button", { name: "Run it back" }).click();
  for (const n of [1, 2, 3, 4, 5, 6, 7]) {
    await answer(page, n, true);
    if (n === 3) { // the 10th answer today closes a set
      await page.getByRole("button", { name: "Finish set" }).click();
      await expect(page.getByRole("heading", { name: "Bonus set done" })).toBeVisible();
      await page.getByRole("button", { name: "Keep going" }).click();
    } else {
      await page.getByRole("button", { name: n === 7 ? "See results" : "Next" }).click();
    }
  }
  await expect(page.getByText("7 of 7 correct")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Up 2 on your last run." })).toBeVisible();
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

