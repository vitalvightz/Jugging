import { expect, test } from "@playwright/test";
import { setup } from "./custom-plan-fixture";

for (const width of [390, 1280]) {
  test(`admin edits and saves a preview without any chat traffic (${width}px)`, async ({ page, baseURL }) => {
    await setup(page, baseURL!, "admin");
    await page.setViewportSize({ width, height: 900 });
    const chatTraffic: string[] = [];
    page.on("request", r => {
      if (/\/(?:api\/chats[/?]|rest\/v1\/(?:rpc\/coach_chat|coach_messages))/.test(r.url())) chatTraffic.push(r.url());
    });
    await page.goto("/admin/chat-view");
    await expect(page).toHaveURL(/\/admin\/chat-preview$/);
    const editor = page.getByRole("form", { name: "Edit chat template" });
    await editor.getByLabel("Your display name").fill("Example dispatcher");
    await editor.getByLabel("Recipient display name").fill("Example depot");
    const message = editor.getByRole("group", { name: "Message 1", exact: true });
    await message.getByLabel("Message text").fill("Example loading bay question.");
    await message.getByLabel("Date").fill("2026-02-25");
    await message.getByLabel("Time").fill("14:26");
    await editor.getByLabel("Brand").selectOption("unlxck");
    const preview = page.getByRole("region", { name: "Template conversation" });
    await expect(preview).toHaveCSS("font-family", /Courier New/);
    await expect(preview).toHaveAttribute("data-brand", "unlxck");
    await expect(preview.getByRole("link", { name: "Back to Maps" })).toHaveCount(0);
    await editor.getByLabel("Brand").selectOption("velocity");
    await editor.getByRole("button", { name: "Add message" }).click();
    const added = editor.getByRole("group", { name: "Message 3", exact: true });
    await added.getByLabel("Message text").fill("A third example.");
    await editor.getByRole("button", { name: "Save & preview" }).click();
    await expect(editor).toHaveCount(0);
    await expect(preview).toHaveAttribute("data-brand", "velocity");
    const maps = preview.locator("header").getByRole("link", { name: "Back to Maps" });
    await expect(maps).toBeVisible();
    await expect(maps).toHaveAttribute("href", "https://www.google.com/maps");
    await expect(preview.getByRole("heading", { name: "Example depot" })).toBeVisible();
    await expect(preview).toContainText("From Example dispatcher");
    await expect(preview).toContainText("25 Feb 2026");
    await expect(preview).toContainText("14:26");
    await expect(preview).toContainText("A third example.");
    await expect(preview.getByText("Preview", { exact: true })).toBeVisible();
    await expect(preview).not.toContainText("Draft · not sent");
    await expect(preview.getByRole("textbox", { name: "Message", exact: true })).toHaveCount(0);
    const openFull = page.getByRole("button", { name: "Full screen", exact: true });
    await openFull.click();
    const full = page.getByRole("dialog", { name: "Full-screen chat preview" });
    await expect(full).toBeVisible();
    const fullMaps = full.locator("header").getByRole("link", { name: "Back to Maps" });
    await expect(fullMaps).toBeVisible();
    await expect(fullMaps).toHaveAttribute("href", "https://www.google.com/maps");
    await expect(full.getByRole("link", { name: "Back to Maps" })).toHaveCount(1);
    await expect(full).toContainText("Example depot");
    await expect(full.getByText("Preview", { exact: true })).toBeVisible();
    await expect(full).not.toContainText("Draft · not sent");
    await expect(full.getByRole("textbox", { name: "Message", exact: true })).toHaveCount(0);
    await expect(full).toHaveCSS("font-family", /Courier New/);
    const bounds = await full.boundingBox();
    expect(bounds?.width).toBe(width);
    expect(bounds?.height).toBe(900);
    if (width === 390) await full.getByRole("button", { name: "Exit full screen" }).click();
    else await page.keyboard.press("Escape");
    await expect(full).not.toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    await page.reload();
    await expect(preview).toContainText("Example loading bay question.");
    await expect(editor).toHaveCount(0);
    await page.getByRole("button", { name: "Edit template" }).click();
    await expect(editor.getByLabel("Recipient display name")).toHaveValue("Example depot");
    expect(chatTraffic).toEqual([]);
  });
}

test("non-admins cannot open the editor directly", async ({ page, baseURL }) => {
  await setup(page, baseURL!, "coach");
  await page.goto("/admin/chat-preview");
  await expect(page).toHaveURL(/\/plans(?:[/?]|$)/);
  await expect(page.getByRole("form", { name: "Edit chat template" })).toHaveCount(0);
});
