import assert from "node:assert/strict";
import test, { type TestContext } from "node:test";
import "./test-dom";
import { NextIntlClientProvider } from "next-intl";
import { act } from "react";
import { createRoot } from "react-dom/client";

import messages from "../messages/en.json";
import { LandingPreviewCard } from "./landing-preview-card";

// jsdom has no IntersectionObserver: report the card as fully in view at once.
class SeenObserver {
  constructor(private readonly callback: IntersectionObserverCallback) {}
  observe(target: Element) {
    this.callback([{ isIntersecting: true, target } as IntersectionObserverEntry], this as unknown as IntersectionObserver);
  }
  disconnect() {}
  unobserve() {}
  takeRecords() { return []; }
}

// jsdom owns window.setTimeout, so route it through the Node globals that
// mock.timers replaces.
function useMockClock(t: TestContext) {
  const originalSet = window.setTimeout;
  const originalClear = window.clearTimeout;
  const globalAny = globalThis as unknown as Record<string, unknown>;
  const originalObserver = globalAny.IntersectionObserver;
  globalAny.IntersectionObserver = SeenObserver;
  t.mock.timers.enable({ apis: ["setTimeout"] });
  window.setTimeout = ((handler: () => void, ms?: number) => globalThis.setTimeout(handler, ms)) as typeof window.setTimeout;
  window.clearTimeout = ((id?: number) => globalThis.clearTimeout(id)) as typeof window.clearTimeout;
  t.after(() => {
    window.setTimeout = originalSet;
    window.clearTimeout = originalClear;
    globalAny.IntersectionObserver = originalObserver;
  });
  return (ms: number) => act(() => t.mock.timers.tick(ms));
}

test("the adjustment plays one change at a time and never reverts", async (t) => {
  const tick = useMockClock(t);
  const container = document.createElement("div");
  document.body.appendChild(container);
  const root = createRoot(container);
  await act(async () =>
    root.render(
      <NextIntlClientProvider locale="en" timeZone="Europe/London" messages={messages}>
        <LandingPreviewCard />
      </NextIntlClientProvider>,
    ));

  const card = () => container.querySelector(".public-today-card")!;
  const decisionOpen = () => container.querySelector(".public-today-decision-slot")!.getAttribute("data-open");
  const changedRows = () =>
    Array.from(container.querySelectorAll(".public-today-block-row"))
      .filter((row) => row.hasAttribute("data-changed"))
      .map((row) => row.querySelector(".public-today-block-name")!.textContent);
  const heavyBagDose = () => container.querySelector(".public-today-block-dose")!.textContent;

  try {
    // Planned: nothing changed yet, the heavy bag at its planned dose.
    assert.equal(card().getAttribute("data-phase"), "planned");
    assert.equal(decisionOpen(), "false");
    assert.deepEqual(changedRows(), []);
    assert.match(heavyBagDose()!, /^5 ×/);

    tick(2199);
    assert.equal(card().getAttribute("data-phase"), "planned", "still planned just before 2200ms");

    // 2200ms: the readiness call, rows untouched.
    tick(1);
    assert.equal(card().getAttribute("data-phase"), "adjusted");
    assert.equal(decisionOpen(), "true");
    assert.deepEqual(changedRows(), []);

    // Then one row every 700ms, each staying changed.
    tick(700);
    assert.deepEqual(changedRows(), ["Heavy bag"]);
    assert.match(heavyBagDose()!, /^4 ×/);
    tick(700);
    assert.deepEqual(changedRows(), ["Heavy bag", "Reaction drills"]);
    tick(700);
    assert.deepEqual(changedRows(), ["Heavy bag", "Reaction drills", "Shadow boxing"]);

    tick(10_000);
    assert.deepEqual(changedRows(), ["Heavy bag", "Reaction drills", "Shadow boxing"], "the end state holds");
    assert.equal(decisionOpen(), "true");
    assert.match(heavyBagDose()!, /^4 ×/);
  } finally {
    act(() => root.unmount());
    container.remove();
  }
});
