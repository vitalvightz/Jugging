import assert from "node:assert/strict";
import test from "node:test";
import { PREVIEW_SEED, demoLocalDateTime, demoMessageOrder, demoWorkspaceFromLegacy, readDemoWorkspace, previewDateLabel, previewStorageKey, readPreviewTemplate } from "./chat-preview.ts";

test("round-trips an editable template without inventing timestamps", () => {
  const mock = structuredClone(PREVIEW_SEED);
  mock.sender = "  Example sender  ";
  mock.recipient = "Example recipient";
  mock.messages[0].date = "2024-02-29";
  mock.messages[0].time = "00:05";
  const loaded = readPreviewTemplate(JSON.stringify(mock));
  assert.equal(loaded?.sender, "Example sender");
  assert.equal(loaded?.recipient, mock.recipient);
  assert.deepEqual(loaded?.messages, mock.messages);
  assert.equal(previewDateLabel("2024-02-29"), "29 Feb 2024");
  assert.notEqual(previewStorageKey("admin-a"), previewStorageKey("admin-b"));
});

test("rejects malformed, impossible and incomplete template records", () => {
  assert.equal(readPreviewTemplate("{oops"), null);
  for (const patch of [
    { date: "2026-02-30" }, { time: "25:00" }, { body: "  " },
    { side: "someone-else" }, { id: PREVIEW_SEED.messages[1].id },
  ]) {
    const mock = structuredClone(PREVIEW_SEED);
    Object.assign(mock.messages[0], patch);
    assert.equal(readPreviewTemplate(JSON.stringify(mock)), null);
  }
  assert.equal(readPreviewTemplate(JSON.stringify({ ...PREVIEW_SEED, sender: "" })), null);
});

test("migrates the old template and restores a separate empty conversation", () => {
  const prior = { ...PREVIEW_SEED, recipient: "Saved recipient" };
  const migrated = demoWorkspaceFromLegacy(JSON.stringify(prior));
  assert.deepEqual(migrated.threads[0].template, prior);
  const next = {
    selectedId: "another",
    threads: [...migrated.threads, { id: "another", template: { ...prior, recipient: "Second", messages: [] } }],
  };
  assert.deepEqual(readDemoWorkspace(JSON.stringify(next)), next);
  assert.equal(readDemoWorkspace(JSON.stringify({ ...next, selectedId: "missing" })), null);
});

test("orders displayed timestamps without changing their timezone", () => {
  assert.deepEqual(demoLocalDateTime(new Date(2026, 11, 12, 14, 26)), { date: "2026-12-12", time: "14:26" });
  const a = PREVIEW_SEED.messages[0], b = { ...a, date: "2026-02-15" };
  assert.ok(demoMessageOrder(a, b) < 0);
});
