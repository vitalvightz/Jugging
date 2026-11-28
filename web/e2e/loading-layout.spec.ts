import { expect, test } from "@playwright/test";
import { mockAthlete } from "./request-journeys";

test.use({ contextOptions: { reducedMotion: "reduce" } });

for (const width of [390, 1280]) {
  test(`loading geometry at ${width}px`, async ({ page, baseURL }) => {
    await page.setViewportSize({ width, height: 900 });
    await mockAthlete(page, baseURL!, { latencyFor: (_method, path) => path === "/api/today" ? 1800 : 0 });
    await page.goto("/today");
    await expect(page.getByRole("heading", { name: "Today", exact: true })).toBeVisible();
    await expect(page.getByLabel("Loading Today")).toHaveCount(0);
    await page.locator('nav a[href="/"]:visible').first().click();
    const pending = page.getByText("Checking today’s training decision…");
    await expect(pending).toBeAttached();
    const companion = page.locator(".overview-primary-session");
    // Let the existing 560ms page entrance finish before measuring the swap.
    await page.waitForTimeout(650);
    const before = await companion.boundingBox();
    await page.screenshot({ path: `/tmp/home-loading-${width}.png` });
    await expect(page.locator(".overview-primary-action")).toBeVisible();
    const after = await companion.boundingBox();
    expect(Math.abs(after!.y - before!.y)).toBeLessThan(2);
    await page.screenshot({ path: `/tmp/home-loaded-${width}.png` });
    await page.goto("/today");
    const loading = page.getByLabel("Loading Today");
    await expect(loading).toBeVisible();
    // Two section-sized boxes with no visible loading copy.
    await expect(loading.locator(":scope > section")).toHaveCount(2);
    expect((await loading.innerText()).trim()).toBe("");
    const commandBefore = await loading.locator(":scope > section").first().boundingBox();
    expect(commandBefore!.height).toBeGreaterThanOrEqual(480);
    const sessionBefore = await loading.locator(":scope > section").last().boundingBox();
    expect(sessionBefore!.y + sessionBefore!.height).toBeGreaterThan(900);
    const shimmer = () => loading.locator(":scope > section").evaluateAll(elements => elements.map(element => {
      const style = getComputedStyle(element, "::after");
      return { animation: style.animationName, position: style.backgroundPosition, duration: style.animationDuration };
    }));
    expect((await shimmer()).every(style => style.animation === "none")).toBe(true);
    await page.emulateMedia({ reducedMotion: "no-preference" });
    expect((await shimmer()).every(style => style.animation.endsWith("skeleton-shimmer") && style.duration === "1.4s")).toBe(true);
    const initial = (await shimmer()).map(style => style.position);
    await expect.poll(async () => (await shimmer()).every((style, index) => style.position !== initial[index])).toBe(true);
    await page.screenshot({ path: `/tmp/today-loading-${width}.png` });
    await page.emulateMedia({ reducedMotion: "reduce" });
    await expect(loading).toHaveCount(0);
    await expect(page.getByRole("heading", { name: "Today", exact: true })).toBeVisible();
    const commandAfter = await page.getByRole("region", { name: "Today overview" }).boundingBox();
    // #3214 keeps the loading reservation but lets loaded guidance fit its content.
    expect(commandAfter!.height).toBeLessThan(commandBefore!.height);
    expect(Math.abs(commandAfter!.y - commandBefore!.y)).toBeLessThan(2);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await page.waitForTimeout(220); // Capture after the opacity reveal.
    await page.screenshot({ path: `/tmp/today-loaded-${width}.png` });
  });
}
