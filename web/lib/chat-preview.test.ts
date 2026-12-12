import assert from "node:assert/strict";
import test from "node:test";
import { PREVIEW_SEED, previewDateLabel, previewStorageKey, readPreviewTemplate } from "./chat-preview.ts";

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
