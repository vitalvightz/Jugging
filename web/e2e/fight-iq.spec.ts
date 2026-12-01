import { expect, test, type Page } from "@playwright/test";
import { isolateFromNetwork } from "./support";
import { mockAthlete, screens } from "./request-journeys";

const questions = [1, 2].map(n => ({
  key: `boxing.distance_striker.00${n}`,
  title: `Read number ${n}`,
  question: `Question ${n}: where do you reset after scoring?`,
  options: [`Far out ${n}`, `Edge of jab range ${n}`, `Inside both jabs ${n}`],
  correct_index: 1,
  explanation: `Explanation ${n}.`,
  takeaway: `Takeaway ${n}.`,
}));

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

test("athletes practise the whole rotation and resume where they left off", async ({ page, baseURL }) => {
  await setup(page, baseURL!);
  await page.goto("/fight-iq");
  await expect(page.getByRole("heading", { name: "Read number 1" })).toBeVisible();
  await expect(page.getByText("Question 1 of 2")).toBeVisible();
  await expect(page.locator('a[href="/fight-iq"]').first()).toBeAttached();
  await page.screenshot({ path: test.info().outputPath("fight-iq-question.png"), fullPage: true });

  await page.getByRole("button", { name: /Edge of jab range 1/ }).click();
  await expect(page.getByRole("heading", { name: "Sharp read." })).toBeVisible();
  await page.screenshot({ path: test.info().outputPath("fight-iq-result.png"), fullPage: true });
  await page.getByRole("button", { name: "Next" }).click();
  await expect(page.getByRole("heading", { name: "Read number 2" })).toBeVisible();

  await page.reload();
  await expect(page.getByRole("heading", { name: "Read number 2" })).toBeVisible();
  await page.getByRole("button", { name: /Far out 2/ }).click();
  await expect(page.getByRole("heading", { name: "Read. Adapt." })).toBeVisible();
  await page.getByRole("button", { name: "See results" }).click();
  await expect(page.getByRole("heading", { name: "1 of 2 correct" })).toBeVisible();
  await expect(page.getByText("Every miss you fix here is one less wrong call in a fight.")).toBeVisible();
  await expect(page.getByText(/last run/)).toHaveCount(0);
  await page.getByRole("button", { name: "Run it back" }).click();
  await expect(page.getByRole("heading", { name: "Read number 1" })).toBeVisible();

  // Second run: both right, so the results show the improvement.
  await page.getByRole("button", { name: /Edge of jab range 1/ }).click();
  await page.getByRole("button", { name: "Next" }).click();
  await page.getByRole("button", { name: /Edge of jab range 2/ }).click();
  await page.getByRole("button", { name: "See results" }).click();
  await expect(page.getByRole("heading", { name: "2 of 2 correct" })).toBeVisible();
  await expect(page.getByText("Up 1 on your last run.")).toBeVisible();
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

