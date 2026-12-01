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

async function setup(page: Page, baseURL: string, access: boolean) {
  await isolateFromNetwork(page, baseURL);
  const storageKey = `sb-${new URL(process.env.NEXT_PUBLIC_SUPABASE_URL ?? "https://stub.supabase.co").hostname.split(".")[0]}-auth-token`;
  await page.addInitScript(([key, value]) => localStorage.setItem(key, value), [storageKey, JSON.stringify({
    access_token: "fight-iq-token", refresh_token: "test-refresh", token_type: "bearer",
    expires_in: 86400, expires_at: Math.floor(Date.now() / 1000) + 86400,
    user: { id: "athlete-1", email: "fighter@example.com", aud: "authenticated", role: "authenticated", app_metadata: {}, user_metadata: {} },
  })]);
  let practiceReads = 0;
  await page.route("**/api/**", async route => {
    const endpoint = new URL(route.request().url()).pathname;
    const json = (body: unknown, status = 200) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
    if (endpoint === "/api/me") {
      return json({ profile: { starting_path: "tracking_first", athlete_id: "athlete-1", email: "fighter@example.com", full_name: "Alex", role: "athlete", access_status: "approved",
        technical_style: ["boxing"], tactical_style: [], stance: "orthodox", professional_status: "amateur", record: "",
        athlete_timezone: "Europe/London", athlete_locale: "en", appearance_mode: "dark", nutrition_profile: {},
        date_of_birth: "1995-01-01", meets_minimum_age: true, is_minor: false, terms_accepted: true, health_consent_granted: true },
      fight_iq_access: access, plan_count: 0, latest_plan: null, latest_intake: null, username_rate_limit: {} });
    }
    if (endpoint === "/api/fight-iq") {
      practiceReads += 1;
      return access ? json({ scope: "style", questions }) : json({ detail: "Fight IQ is not available yet" }, 403);
    }
    return json({});
  });
  return { practiceReads: () => practiceReads };
}

test("athletes outside the test group are sent to Today's Watch", async ({ page, baseURL }) => {
  const api = await setup(page, baseURL!, false);
  await page.goto("/fight-iq");
  await expect(page.getByText("Fight IQ questions show up in Today's Watch.")).toBeVisible();
  await expect(page.getByRole("link", { name: "Go to Today" })).toBeVisible();
  await expect(page.locator('a[href="/fight-iq"]')).toHaveCount(0);
  expect(api.practiceReads()).toBe(0);
});

test("the test group practises the whole rotation and resumes where they left off", async ({ page, baseURL }) => {
  await setup(page, baseURL!, true);
  await page.goto("/fight-iq");
  await expect(page.getByRole("heading", { name: "Read number 1" })).toBeVisible();
  await expect(page.getByText("Practice · 1 / 2")).toBeVisible();
  await expect(page.locator('a[href="/fight-iq"]').first()).toBeAttached();
  await page.screenshot({ path: test.info().outputPath("fight-iq-question.png"), fullPage: true });

  await page.getByRole("button", { name: /Edge of jab range 1/ }).click();
  await expect(page.getByRole("heading", { name: "Sharp read." })).toBeVisible();
  await page.screenshot({ path: test.info().outputPath("fight-iq-result.png"), fullPage: true });
  await page.getByRole("button", { name: "Next question" }).click();
  await expect(page.getByRole("heading", { name: "Read number 2" })).toBeVisible();

  await page.reload();
  await expect(page.getByRole("heading", { name: "Read number 2" })).toBeVisible();
  await page.getByRole("button", { name: /Far out 2/ }).click();
  await expect(page.getByRole("heading", { name: "Read. Adapt." })).toBeVisible();
  await page.getByRole("button", { name: "See your score" }).click();
  await expect(page.getByRole("heading", { name: "1 / 2 sharp reads." })).toBeVisible();
  await page.getByRole("button", { name: "Practise again" }).click();
  await expect(page.getByRole("heading", { name: "Read number 1" })).toBeVisible();
});

test("phones reach Fight IQ from Home, since they have no sidebar", async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await mockAthlete(page, baseURL!, { fightIQAccess: true });
  await page.goto("/");
  await expect(screens.homeReady(page)).toBeVisible();
  const link = page.getByRole("link", { name: /Fight IQ: practise your fight reads/ });
  await expect(link).toBeVisible();
  await link.scrollIntoViewIfNeeded();
  await page.waitForTimeout(800);
  await page.screenshot({ path: test.info().outputPath("home-fight-iq.png") });
  await expect(link).toHaveAttribute("href", "/fight-iq");
});

test("phones outside the test group see no Fight IQ link on Home", async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await mockAthlete(page, baseURL!);
  await page.goto("/");
  await expect(screens.homeReady(page)).toBeVisible();
  await expect(page.locator('a[href="/fight-iq"]')).toHaveCount(0);
});
