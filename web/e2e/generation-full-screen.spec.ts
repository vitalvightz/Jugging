import { expect, test } from "@playwright/test";
import { isolateFromNetwork } from "./support";

test("the camp build runs full screen and holds still", async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await isolateFromNetwork(page, baseURL!);
  const storageKey = `sb-${new URL(process.env.NEXT_PUBLIC_SUPABASE_URL ?? "https://stub.supabase.co").hostname.split(".")[0]}-auth-token`;
  await page.addInitScript(([key, value]) => localStorage.setItem(key, value), [storageKey, JSON.stringify({
    access_token: "generation-test-token", refresh_token: "fixture", token_type: "bearer",
    expires_at: Math.floor(Date.now() / 1000) + 86400,
    user: { id: "athlete-1", email: "fighter@example.com", aud: "authenticated", role: "authenticated", app_metadata: {}, user_metadata: {} },
  })]);
  const job = {
    job_id: "job-1", athlete_id: "athlete-1", client_request_id: "req-1", status: "running",
    created_at: new Date().toISOString(), updated_at: new Date().toISOString(), started_at: new Date().toISOString(),
    progress_milestones: [{ code: "designing_camp", label: "Designing your camp", detail: "", at: new Date().toISOString() }],
  };
  await page.route("**/api/**", async route => {
    const endpoint = new URL(route.request().url()).pathname;
    if (endpoint === "/api/me") {
      return route.fulfill({ json: {
        profile: { athlete_id: "athlete-1", full_name: "Alex", role: "athlete", access_status: "approved",
          technical_style: ["boxing"], tactical_style: [], athlete_timezone: "Europe/London", athlete_locale: "en",
          appearance_mode: "dark", nutrition_profile: {}, date_of_birth: "1995-01-01", meets_minimum_age: true,
          is_minor: false, terms_accepted: true, health_consent_granted: true },
        plan_count: 0, latest_plan: null, username_rate_limit: {},
        latest_intake: { athlete: { full_name: "Alex", technical_style: ["boxing"], tactical_style: [] }, no_scheduled_fight: true },
      } });
    }
    // A build already running, so the page reconnects to it.
    if (endpoint.startsWith("/api/generation-jobs")) return route.fulfill({ json: job });
    return route.fulfill({ json: {} });
  });
  await page.goto("/generate");
  const screen = page.getByRole("dialog", { name: "Building your camp" });
  await expect(screen.getByRole("heading", { name: "YOUR CAMP IS TAKING SHAPE" })).toBeVisible();
  await page.waitForTimeout(600);
  await page.screenshot({ path: test.info().outputPath("generation.png") });
  // Nothing of the app's tab bar shows through, and the screen never bounces.
  expect(await page.evaluate(() => {
    const atBottom = document.elementFromPoint(window.innerWidth / 2, window.innerHeight - 20);
    return Boolean(atBottom?.closest('[role="dialog"]')) && !atBottom?.closest(".mobile-tab-bar");
  })).toBe(true);
  expect(await screen.evaluate(el => getComputedStyle(el).overscrollBehaviorY)).toBe("none");
  await page.getByRole("button", { name: "Back to Home. Your build keeps going" }).click();
  await expect(page).toHaveURL(/\/$/);
});
