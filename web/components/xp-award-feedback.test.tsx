import "./test-dom";

import test from "node:test";
import assert from "node:assert/strict";
import { act } from "react";
import { createRoot } from "react-dom/client";

import { ToastProvider } from "./toast-provider";
import { XpAwardFeedback } from "./xp-award-feedback";
import { XpContext, type XpFeedbackEvent } from "./xp-provider";
import { createFreshXpProgress } from "../lib/xp-progress";

async function renderFeedback(feedback: XpFeedbackEvent, onDismiss: () => void) {
  const container = document.createElement("div");
  document.body.append(container);
  const root = createRoot(container);
  await act(async () => {
    root.render(
      <XpContext.Provider value={{ progress: createFreshXpProgress(), isHydrated: true, isRefreshing: false, error: null, feedback, refresh: async () => {}, dismissFeedback: onDismiss }}>
        <ToastProvider><XpAwardFeedback /></ToastProvider>
      </XpContext.Provider>,
    );
  });
  return { container, unmount: async () => { await act(async () => root.unmount()); container.remove(); } };
}

test("recovery complete is a full-screen dialog with the XP earned, dismissed by Continue", async () => {
  let dismissed = 0;
  const view = await renderFeedback({ kind: "completion", activity: "rehab", amount: 50 }, () => { dismissed += 1; });
  try {
    const dialog = view.container.querySelector('[role="dialog"]');
    assert.ok(dialog);
    assert.equal(dialog.getAttribute("aria-modal"), "true");
    assert.equal(view.container.querySelector("#xp-recovery-title")?.textContent, "Rehab complete");
    assert.match(dialog.textContent ?? "", /Another step towards full capacity\./);
    assert.equal(view.container.querySelector(".xp-recovery-amount")?.textContent, "+50 XP");
    assert.match(dialog.textContent ?? "", /Daily rehabilitation completed/);
    const button = view.container.querySelector<HTMLButtonElement>(".xp-recovery-continue");
    assert.equal(document.activeElement, button);
    await act(async () => { button!.click(); });
    assert.equal(dismissed, 0, "waits for the exit animation");
    await act(async () => { await new Promise((resolve) => setTimeout(resolve, 300)); });
    assert.equal(dismissed, 1);
  } finally {
    await view.unmount();
  }
});

test("recovery complete without XP shows no XP line", async () => {
  const view = await renderFeedback({ kind: "completion", activity: "rehab", amount: 0 }, () => {});
  try {
    assert.ok(view.container.querySelector('[role="dialog"]'));
    assert.equal(view.container.querySelector(".xp-recovery-award"), null);
  } finally {
    await view.unmount();
  }
});

test("session complete uses the full-screen celebration with training copy", async () => {
  const view = await renderFeedback({ kind: "completion", activity: "session", amount: 75 }, () => {});
  try {
    const dialog = view.container.querySelector('[role="dialog"][aria-modal="true"]');
    assert.ok(dialog);
    assert.equal(dialog.querySelector("h2")?.textContent, "Session complete");
    assert.equal(dialog.querySelector(".xp-recovery-copy")?.textContent, "Your training has been logged.");
    assert.equal(dialog.querySelector(".xp-recovery-amount")?.textContent, "+75 XP");
    assert.equal(dialog.querySelector(".xp-recovery-award-label")?.textContent, "Training session completed");
  } finally {
    await view.unmount();
  }
});
