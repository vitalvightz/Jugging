import assert from "node:assert/strict";
import test, { type TestContext } from "node:test";
import "./test-dom";
import { NextIntlClientProvider } from "next-intl";
import { act } from "react";
import { createRoot } from "react-dom/client";

import messages from "../messages/en.json";
import { LandingTour, TOUR_SCREEN_MS } from "./landing-tour";

// jsdom has no IntersectionObserver: report the tour as in view at once.
class SeenObserver {
  constructor(private readonly callback: IntersectionObserverCallback) {}
  observe(target: Element) {
    this.callback([{ isIntersecting: true, target } as IntersectionObserverEntry], this as unknown as IntersectionObserver);
  }
  disconnect() {}
  unobserve() {}
  takeRecords() { return []; }
}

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

async function mount() {
  const container = document.createElement("div");
  document.body.appendChild(container);
  const root = createRoot(container);
  await act(async () =>
    root.render(
      <NextIntlClientProvider locale="en" timeZone="Europe/London" messages={messages}>
        <LandingTour><p>hero</p></LandingTour>
      </NextIntlClientProvider>,
    ));
  const phone = container.querySelector<HTMLElement>(".tour-phone")!;
  phone.setPointerCapture = () => {};
  return {
    shown: () => container.querySelector('.tour-phone img[data-active="true"]')?.getAttribute("src"),
    pick: (name: string) => act(() => Array.from(container.querySelectorAll("button")).find((b) => b.textContent?.includes(name))!.click()),
    // jsdom has no PointerEvent: give a MouseEvent the pointer fields React reads.
    pointer: (type: string, clientX: number) =>
      act(() => {
        const event = new window.MouseEvent(type, { bubbles: true, clientX });
        Object.defineProperties(event, { pointerType: { value: "touch" }, pointerId: { value: 1 } });
        phone.dispatchEvent(event);
      }),
    phone,
    // A capture's place in the row, in screen widths from the one showing.
    at: (name: string) => (phone.querySelector(`img[src$="/${name}.webp"]`) as HTMLElement).style.getPropertyValue("--tour-at"),
    cleanup: () => { act(() => root.unmount()); container.remove(); },
  };
}

test("the tour moves on by itself and loops", async (t) => {
  const tick = useMockClock(t);
  const ui = await mount();
  try {
    assert.equal(ui.shown(), "/brand/tour/rounds.webp");
    tick(TOUR_SCREEN_MS - 1);
    assert.equal(ui.shown(), "/brand/tour/rounds.webp");
    tick(1);
    assert.equal(ui.shown(), "/brand/tour/sets.webp");
    for (let i = 0; i < 5; i++) tick(TOUR_SCREEN_MS);
    assert.equal(ui.shown(), "/brand/tour/camp.webp", "wraps after Fight IQ");
  } finally {
    ui.cleanup();
  }
});

test("picking a feature shows it and gives it its full time", async (t) => {
  const tick = useMockClock(t);
  const ui = await mount();
  try {
    tick(TOUR_SCREEN_MS - 500);
    ui.pick("Weight");
    assert.equal(ui.shown(), "/brand/tour/weight.webp");
    assert.equal(ui.at("weight"), "0");
    // Weight is nearer going back round the row, so Rounds slides out to the right.
    assert.equal(ui.at("rounds"), "1");
    // Sparring and Injury lay between and change sides without sliding across.
    const snapped = (name: string) => ui.phone.querySelector(`img[src$="/${name}.webp"]`)?.hasAttribute("data-snap");
    assert.ok(snapped("injury") && snapped("sparring") && !snapped("weight") && !snapped("rounds"));
    tick(TOUR_SCREEN_MS - 1);
    assert.equal(ui.shown(), "/brand/tour/weight.webp");
  } finally {
    ui.cleanup();
  }
});

test("a swipe follows the finger, holds the tour, and moves to the next or previous screen", async (t) => {
  const tick = useMockClock(t);
  const ui = await mount();
  try {
    ui.pointer("pointerdown", 200);
    ui.pointer("pointermove", 170);
    assert.equal(ui.phone.dataset.dragging, "true");
    assert.equal(ui.phone.style.getPropertyValue("--tour-drag"), "-30px", "the row moves with the finger");
    assert.equal(ui.at("sets"), "1", "the next screen waits just right of the one showing");
    tick(TOUR_SCREEN_MS * 2);
    assert.equal(ui.shown(), "/brand/tour/rounds.webp", "held while the finger is down");
    ui.pointer("pointerup", 170);
    assert.equal(ui.shown(), "/brand/tour/rounds.webp", "a short drag springs back");

    ui.pointer("pointerdown", 200);
    ui.pointer("pointermove", 120);
    ui.pointer("pointerup", 120);
    assert.equal(ui.shown(), "/brand/tour/sets.webp");

    ui.pointer("pointerdown", 100);
    ui.pointer("pointermove", 180);
    ui.pointer("pointerup", 180);
    assert.equal(ui.shown(), "/brand/tour/rounds.webp", "swipe right goes back");
  } finally {
    ui.cleanup();
  }
});

test("the caption keeps one height across screens, so the page never shifts", async (t) => {
  useMockClock(t);
  const ui = await mount();
  try {
    const lines = ui.phone.ownerDocument.querySelectorAll(".tour-caption-text");
    assert.equal(lines.length, 7, "every screen's line is laid in the caption");
    assert.equal(ui.phone.ownerDocument.querySelectorAll('.tour-caption-text[data-active="true"]').length, 1);
  } finally {
    ui.cleanup();
  }
});

test("the arrows under the phone step to the next and previous screens", async (t) => {
  useMockClock(t);
  const ui = await mount();
  try {
    const arrow = (label: string) => act(() => ui.phone.ownerDocument.querySelector<HTMLButtonElement>(`button[aria-label="${label}"]`)!.click());
    const title = () => ui.phone.ownerDocument.querySelector(".tour-nav-title")?.textContent;
    assert.equal(title(), "02 / 07Run rounds");
    arrow("Next screen");
    assert.equal(ui.shown(), "/brand/tour/sets.webp");
    assert.equal(title(), "03 / 07Log sets");
    arrow("Previous screen");
    arrow("Previous screen");
    assert.equal(ui.shown(), "/brand/tour/camp.webp");
    arrow("Previous screen");
    assert.equal(ui.shown(), "/brand/tour/iq.webp", "wraps back to Fight IQ");
  } finally {
    ui.cleanup();
  }
});
