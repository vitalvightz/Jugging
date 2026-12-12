import { expect, test } from "@playwright/test";
import { setup } from "./custom-plan-fixture";

for (const width of [390, 1280]) {
  test(`admin opens chat, edits inline and switches recipients without sending (${width}px)`, async ({ page, baseURL }) => {
    await setup(page, baseURL!, "admin");
    await page.setViewportSize({ width, height: 900 });
    const chatTraffic: string[] = [];
    page.on("request", r => {
      if (/\/(?:api\/chats[/?]|rest\/v1\/(?:rpc\/coach_chat|coach_messages))/.test(r.url())) chatTraffic.push(r.url());
    });
    await page.goto("/admin/chat-preview");
    await expect(page).toHaveURL(/\/admin\/chat-view$/);
    const workspace = page.getByRole("region", { name: "Admin Chat View" });
    const sidebar = page.getByRole("complementary", { name: "Conversation controls" });
    const chat = page.getByRole("region", { name: "Demo conversation", exact: true });
    const transcript = chat.getByRole("region", { name: "Demo messages" });
    await expect(workspace.getByRole("heading", { name: "Chat View" })).toBeVisible();
    await expect(chat.getByRole("heading", { name: "Example Customer" })).toBeVisible();
    await expect(workspace).toHaveCSS("font-family", /Courier New/);
    await sidebar.getByLabel("Brand").selectOption("unlxck");
    await expect(workspace).toHaveAttribute("data-brand", "unlxck");
    await sidebar.getByLabel("Brand").selectOption("velocity");
    const composer = chat.getByRole("form", { name: "Add demo message" });
    await composer.getByLabel("Demo message").fill("Example loading bay question.");
    await composer.getByRole("button", { name: "Add to demo" }).click();
    await expect(transcript).toContainText("Example loading bay question.");
    await transcript.getByRole("button", { name: "Edit message 3", exact: true }).click();
    const inline = chat.getByRole("form", { name: "Edit message" });
    await inline.getByLabel("Date").fill("2026-02-25");
    await inline.getByLabel("Time").fill("14:26");
    await inline.getByLabel("From").selectOption("recipient");
    await inline.getByRole("button", { name: "Save message" }).click();
    await expect(inline).toHaveCount(0);
    await expect(transcript).toContainText("25 Feb 2026");
    await expect(transcript).toContainText("DEMO · 14:26");
    await sidebar.getByRole("button", { name: "New recipient" }).click();
    await sidebar.getByLabel("Recipient display name").fill("Example depot");
    await sidebar.getByRole("button", { name: "Open demo chat" }).click();
    await expect(chat.getByRole("heading", { name: "Example depot" })).toBeVisible();
    await expect(transcript).not.toContainText("Example loading bay question.");
    await page.reload();
    await expect(chat.getByRole("heading", { name: "Example depot" })).toBeVisible();
    await sidebar.getByRole("combobox", { name: "Recipient", exact: true }).selectOption({ label: "Example Customer" });
    await expect(transcript).toContainText("Example loading bay question.");
    await expect(workspace).toContainText("Nothing is sent");
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    expect(chatTraffic).toEqual([]);
  });
}

test("non-admins cannot open the editor directly", async ({ page, baseURL }) => {
  await setup(page, baseURL!, "coach");
  await page.goto("/admin/chat-view");
  await expect(page).toHaveURL(/\/plans(?:[/?]|$)/);
  await expect(page.getByRole("region", { name: "Admin Chat View" })).toHaveCount(0);
});
