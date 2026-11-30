import { expect, test, type Page } from "@playwright/test";
import { mkdirSync } from "node:fs";
import fixtures from "./fixtures/rehab-today.json";
import { isolateFromNetwork } from "./support";

const shots = process.env.SKIN_CARE_SCREENSHOTS;
const notice = (code: string, id: string, title: string, action: string) => ({
  code, injury_id: id, chip: "SKIN CARE", title, action, detail: "Keep it clean and covered while it heals.", tone: "amber" });
const skin = (id: string, label: string, area: string, location: string, type: string, surface_class: string) => ({
  id, athlete_id: "a", source: "checkin", body_area: area, canonical_location: location, side: "left", label,
  description: `${area}: ${type}`, display_injury_type: type, severity: "mild",
  status: "open", surface_class, created_at: "2026-10-01T00:00:00Z", updated_at: "2026-10-01T00:00:00Z",
  rehab_decision: { outcome: "wound_care", summary: "Follow the skin-care guidance for this injury.", reason_codes: ["surface_wound_care"] } });

async function open(page: Page, baseURL: string, mode: "multiple" | "rest" | "resolved") {
  await isolateFromNetwork(page, baseURL);
  const source = structuredClone(fixtures.chest).profile;
  const view: any = structuredClone(fixtures.chest).view;
  const profile = { ...source, profile: { ...source.profile, private_trial_ack_at: "2026-10-05T12:00:00Z" } };
  if (mode !== "resolved") {
    const graze = skin("graze-1", "Left elbow graze", "Left elbow", "elbow", "abrasion", "stable_surface");
    const cut = skin("cut-1", "Left eyebrow cut", "Left eyebrow", "eyebrow", "cut", "surface_local_restriction");
    view.open_injuries = mode === "multiple" ? [...view.open_injuries, graze, cut] : [graze];
    const cutItem = { injury_id: "cut-1", label: "Left eyebrow cut", injury_type: "cut", code: "skin_local_protection", status: "Protect area",
      stop_rule: "Stop if it reopens or bleeds." };
    const grazeItem = { injury_id: "graze-1", label: "Left elbow graze", injury_type: "graze", code: "skin_care", status: "Daily care",
      stop_rule: "Stop if it opens or bleeds." };
    const items = mode === "multiple" ? [cutItem, grazeItem] : [grazeItem];
    view.today.surface_care = { status: items[0].status, items,
      daily_care: [{ key: "clean", label: "Clean", text: "Rinse gently" },
        { key: "cover", label: "Cover", text: mode === "multiple" ? "Cover each one" : "Keep it covered" },
        { key: "protect", label: "Protect", text: "Avoid friction" }],
      training_precautions: mode === "multiple"
        ? ["Left eyebrow cut: no rubbing or contact on it.", "Left elbow graze: cover it before every session."]
        : ["Cover it before every session."],
      contact_rule: "Covering it doesn't clear contact. Clinician and contact restrictions still apply.",
      watch_for: ["Spreading redness", "Heat or swelling", "Pus or fever", "Worsening pain"],
      get_help: ["Seek medical help for signs of infection, worsening pain or swelling.", "If dirt stays in it after rinsing."],
      urgent_help: "Get urgent help for uncontrolled bleeding, deep or gaping wounds, embedded objects or changes in sensation, movement or circulation. Never remove embedded objects." };
    view.today.primary_safety_notice = mode === "multiple"
      ? notice("skin_local_protection", "cut-1", "Protect the area", "Protect the left eyebrow cut from rubbing or contact.")
      : notice("skin_care", "graze-1", "Skin care active", "Keep the left elbow graze clean and covered.");
  }
  if (mode === "rest") Object.assign(view.today, { session_scope: "next", recommendation_state: "train_as_planned", decision_tier: "green" });
  const now = new Date(`${view.today.training_day}T12:05:00Z`);
  await page.clock.setFixedTime(now);
  const key = `sb-${new URL(process.env.NEXT_PUBLIC_SUPABASE_URL ?? "https://stub.supabase.co").hostname.split(".")[0]}-auth-token`;
  await page.addInitScript(([k, v]) => localStorage.setItem(k, v), [key, JSON.stringify({ access_token: "t", refresh_token: "f",
    token_type: "bearer", expires_at: now.getTime() / 1000 + 86400, user: { id: profile.profile.athlete_id, aud: "authenticated", role: "authenticated", app_metadata: {}, user_metadata: {} } })]);
  await page.route("**/api/**", route => {
    const path = new URL(route.request().url()).pathname;
    return route.fulfill({ json: path === "/api/me" ? profile : path === "/api/today" ? view : path === "/api/plans" ? [] : {} });
  });
  await page.goto("/today");
}

for (const mode of ["multiple", "rest", "resolved"] as const) {
  test(`Skin Care Routine on Today: ${mode} at 375px`, async ({ page, baseURL }) => {
    await page.setViewportSize({ width: 375, height: 844 });
    await open(page, baseURL!, mode);
    const row = page.getByRole("region", { name: "Skin Care Routine" });
    if (mode === "resolved") { await expect(page.locator(".today-shell")).toBeVisible(); await expect(row).toHaveCount(0); return; }
    await expect(row).toBeVisible();
    await expect(row.locator(".ex-row-meta")).toHaveText(mode === "multiple" ? "2 skin injuries · Protect area" : "Left elbow graze · Daily care");
    expect((await row.boundingBox())!.height).toBeLessThan(80);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    if (shots) { mkdirSync(shots, { recursive: true }); await row.scrollIntoViewIfNeeded(); await page.evaluate(() => scrollBy(0, -200));
      await page.screenshot({ path: `${shots}/${mode}-today.png` }); }
    await row.locator(".ex-row-toggle").click();
    const screen = page.getByRole("dialog", { name: "Skin Care Routine" });
    await expect(screen).toContainText("Left elbow graze");
    await page.waitForTimeout(500);
    if (shots) {
      await page.screenshot({ path: `${shots}/${mode}-detail.png` });
      await screen.getByRole("heading", { name: "Get it checked" }).scrollIntoViewIfNeeded();
      await page.screenshot({ path: `${shots}/${mode}-detail-end.png` });
    }
  });
}
