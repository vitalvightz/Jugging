import { expect, test, type Page } from "@playwright/test";
import { setup } from "./custom-plan-fixture";

type Stored = { id: number; body: string; side: "admin" | "athlete"; sent_at: string };
function store() {
  const messages: Stored[] = [];
  let readThrough = 0;
  return { messages, readThrough: () => readThrough, see: (id: number) => { readThrough = Math.max(readThrough, id); } };
}

async function fixture(page: Page, baseURL: string, role: "admin" | "athlete", state: ReturnType<typeof store>, linked = true) {
  await setup(page, baseURL, role);
  await page.route("**/rest/v1/rpc/velocity_chat_*", async route => {
    const path = new URL(route.request().url()).pathname;
    const body = route.request().postDataJSON();
    if (path.endsWith("_thread")) return route.fulfill({ json: linked ? {
      can_customize: role === "admin", contact_name: role === "admin" ? "Example recipient" : "Example dispatcher",
      contact_avatar: null, other_read_through: role === "admin" ? state.readThrough() : 0,
      messages: state.messages.map(m => ({ ...m, mine: m.side === role })),
    } : null });
    if (path.endsWith("_post")) {
      expect(linked).toBe(true);
      expect(Object.keys(body).sort()).toEqual(["p_body", "p_client_id"]);
      state.messages.push({ id: state.messages.length + 1, body: body.p_body, side: role, sent_at: new Date().toISOString() });
      return route.fulfill({ json: true });
    }
    if (path.endsWith("_seen") && role === "athlete") state.see(body.p_message_id);
    return route.fulfill({ json: true });
  });
}

test("admin opens Velocity Live, changes local appearance, and sends to the linked inbox", async ({ page, baseURL }) => {
  const state = store();
  await fixture(page, baseURL!, "admin", state);
  await page.setViewportSize({ width: 390, height: 900 });
  await page.goto("/admin/chat-preview");
  await expect(page).toHaveURL(/\/admin\/chat-view$/);
  const chat = page.getByRole("region", { name: "Velocity conversation" });
  await expect(chat.getByText("Live", { exact: true })).toBeVisible();
  await expect(chat).toHaveCSS("font-family", /Courier New/);
  await chat.getByRole("button", { name: "Edit display" }).click();
  await chat.getByLabel("Contact display name").fill("Example depot");
  await chat.getByRole("button", { name: "Save display" }).click();
  await expect(chat.getByRole("heading", { name: "Example depot" })).toBeVisible();
  await chat.getByRole("textbox", { name: "Message", exact: true }).fill("Loading bay status?");
  await chat.getByRole("button", { name: "Send", exact: true }).click();
  await expect(chat.getByText("Loading bay status?")).toBeVisible();
  await expect(chat.getByText(/ · Sent$/)).toBeVisible();
  await expect(chat.getByText(/ · Read$/)).toHaveCount(0);
  expect(state.messages.map(m => m.body)).toEqual(["Loading bay status?"]);
  await page.reload();
  await expect(chat.getByRole("heading", { name: "Example depot" })).toBeVisible();
  state.see(1); // The recipient-side test below verifies what causes this acknowledgement.
  await expect(chat.getByText(/ · Read$/)).toBeVisible({ timeout: 8000 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
});

test("recipient reads an incoming message in their own inbox and can reply", async ({ page, baseURL }) => {
  const state = store();
  state.messages.push({ id: 1, side: "admin", body: "Incoming dispatch note", sent_at: new Date().toISOString() });
  await fixture(page, baseURL!, "athlete", state);
  await page.goto("/velocity/chat");
  await page.bringToFront();
  const chat = page.getByRole("region", { name: "Velocity conversation" });
  await expect(chat.getByText("Incoming dispatch note")).toBeVisible();
  await expect.poll(state.readThrough).toBe(1);
  await expect(chat.getByRole("button", { name: "Edit display" })).toHaveCount(0);
  await chat.getByRole("textbox", { name: "Message", exact: true }).fill("Received");
  await chat.getByRole("button", { name: "Send", exact: true }).click();
  await expect(chat.getByText("Received", { exact: true })).toBeVisible();
  expect(state.messages.at(-1)?.side).toBe("athlete");
});

test("an unlinked account gets no Velocity composer", async ({ page, baseURL }) => {
  await fixture(page, baseURL!, "athlete", store(), false);
  await page.goto("/velocity/chat");
  await expect(page.getByText("No Velocity conversation is linked to this account.")).toBeVisible();
  await expect(page.getByRole("form", { name: "Send message" })).toHaveCount(0);
});
