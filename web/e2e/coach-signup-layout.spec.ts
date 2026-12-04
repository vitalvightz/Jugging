import { expect, test } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import { grantSignupAccess, isolateFromNetwork } from "./support";

test("coach signup choice is accessible on mobile", async ({
  page,
  baseURL,
}, info) => {
  await isolateFromNetwork(page, baseURL!);
  await grantSignupAccess(page, baseURL!);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/signup");
  await page.getByRole("radio", { name: "Coach", exact: true }).check();
  await expect(
    page.getByRole("radio", { name: "Athlete", exact: true }),
  ).not.toBeChecked();
  await expect(
    page.getByText("Manage your fighters.", { exact: true }),
  ).toBeVisible();
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  ).toBe(true);
  await page.screenshot({
    path: info.outputPath("coach-signup-mobile.png"),
    fullPage: true,
  });
  const result = await new AxeBuilder({ page })
    .include("main")
    .withTags(["wcag2a", "wcag2aa", "wcag21aa"])
    .analyze();
  expect(
    result.violations.filter((v) =>
      ["serious", "critical"].includes(v.impact ?? ""),
    ),
  ).toEqual([]);
});

test("unlxck.com opens on the coaches page, and the fighter page links back to it", async ({ page, baseURL }) => {
  await isolateFromNetwork(page, baseURL!);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1, name: "Coach more fighters. Compromise less." })).toBeVisible();
  await page.getByRole("link", { name: /Training yourself\?/ }).click();
  await expect(page).toHaveURL(/\/fighters$/);
  await expect(page.getByRole("link", { name: "Start training" }).first()).toBeVisible();
});

test("unlxck.com remembers the landing page this device last chose", async ({ page, baseURL }) => {
  await isolateFromNetwork(page, baseURL!);
  await page.setViewportSize({ width: 390, height: 844 });
  const stored = () => page.evaluate(() => localStorage.getItem("unlxck.landing"));
  await page.goto("/fighters");
  await expect(page.getByRole("link", { name: "Start training" }).first()).toBeVisible();
  // The page is server-rendered, so it shows before it hydrates and stores the choice.
  await expect.poll(stored).toBe("fighter");
  await page.goto("/");
  await expect(page.getByRole("link", { name: "Start training" }).first()).toBeVisible();
  // Showing it on unlxck.com doesn't change the stored choice.
  expect(await stored()).toBe("fighter");
  await page.goto("/coaches");
  await expect(page.getByRole("heading", { level: 1, name: "Coach more fighters. Compromise less." })).toBeVisible();
  await expect.poll(stored).toBe("coach");
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1, name: "Coach more fighters. Compromise less." })).toBeVisible();
});

test("the fighter page's coach link opens the coaches page, which opens signup with Coach picked", async ({ page, baseURL }) => {
  await isolateFromNetwork(page, baseURL!);
  await grantSignupAccess(page, baseURL!);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/fighters");
  await page.getByRole("link", { name: "See every fighter's week" }).click();
  await expect(page).toHaveURL(/\/coaches$/);
  await expect(page.getByRole("heading", { level: 1, name: "Coach more fighters. Compromise less." })).toBeVisible();
  await page.getByRole("link", { name: "Start coaching with UNLXCK" }).first().click();
  await expect(page).toHaveURL(/\/signup\?role=coach$/);
  await expect(page.getByRole("radio", { name: "Coach", exact: true })).toBeChecked();
  // Still changeable.
  await page.getByRole("radio", { name: "Athlete", exact: true }).check();
  await expect(page.getByRole("radio", { name: "Coach", exact: true })).not.toBeChecked();
});
