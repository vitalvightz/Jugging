import assert from "node:assert/strict";
import test, { type TestContext } from "node:test";
import "./test-dom";
import { NextIntlClientProvider } from "next-intl";
import { act } from "react";
import { createRoot } from "react-dom/client";

import messages from "../messages/en.json";
import { LandingShowcase, SHOWCASE_SLIDE_MS, type ShowcaseSlide } from "./landing-showcase";

const slides: ShowcaseSlide[] = [
  { id: "today", src: "/showcase/today.webp" },
  { id: "plan", src: "/showcase/plan.webp" },
  { id: "timer", src: "/showcase/timer.webp" },
];

// jsdom has no IntersectionObserver: report the section as in view at once.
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
  t.mock.timers.enable({ apis: ["setTimeout", "Date"] });
  window.setTimeout = ((handler: () => void, ms?: number) => globalThis.setTimeout(handler, ms)) as typeof window.setTimeout;
  window.clearTimeout = ((id?: number) => globalThis.clearTimeout(id)) as typeof window.clearTimeout;
  t.after(() => {
    window.setTimeout = originalSet;
    window.clearTimeout = originalClear;
    globalAny.IntersectionObserver = originalObserver;
  });
  return (ms: number) => act(() => t.mock.timers.tick(ms));
}

async function mount(list: readonly ShowcaseSlide[] = slides) {
  const container = document.createElement("div");
  document.body.appendChild(container);
  const root = createRoot(container);
  await act(async () =>
    root.render(
      <NextIntlClientProvider locale="en" timeZone="Europe/London" messages={messages}>
        <LandingShowcase slides={list} />
      </NextIntlClientProvider>,
    ));
  return {
    container,
    selected: () => container.querySelector('[role="tab"][aria-selected="true"]')?.textContent ?? null,
    visibleImage: () => container.querySelector('img[data-active="true"]')?.getAttribute("alt") ?? null,
    tab: (name: string) => Array.from(container.querySelectorAll<HTMLButtonElement>('[role="tab"]')).find((tab) => tab.textContent?.startsWith(name))!,
    pause: () => container.querySelector<HTMLButtonElement>(".public-showcase-pause")!,
    cleanup: () => { act(() => root.unmount()); container.remove(); },
  };
}

test("with no screenshots the section is not rendered", async (t) => {
  useMockClock(t);
  const ui = await mount([]);
  try {
    assert.equal(ui.container.innerHTML, "");
  } finally {
    ui.cleanup();
  }
});

test("plays each screen in turn and loops back to the first", async (t) => {
  const tick = useMockClock(t);
  const ui = await mount();
  try {
    assert.match(ui.selected()!, /^Today's call/);
    assert.equal(ui.visibleImage(), "Unlxck app screen: Today's call");
    tick(SHOWCASE_SLIDE_MS - 1);
    assert.match(ui.selected()!, /^Today's call/);
    tick(1);
    assert.match(ui.selected()!, /^Your fight camp/);
    assert.equal(ui.visibleImage(), "Unlxck app screen: Your fight camp");
    tick(SHOWCASE_SLIDE_MS);
    assert.match(ui.selected()!, /^Run the session/);
    tick(SHOWCASE_SLIDE_MS);
    assert.match(ui.selected()!, /^Today's call/, "loops after the last screen");
  } finally {
    ui.cleanup();
  }
});

test("picking a screen shows it and gives it its full time", async (t) => {
  const tick = useMockClock(t);
  const ui = await mount();
  try {
    tick(SHOWCASE_SLIDE_MS - 1000);
    act(() => ui.tab("Run the session").click());
    assert.match(ui.selected()!, /^Run the session/);
    tick(SHOWCASE_SLIDE_MS - 1);
    assert.match(ui.selected()!, /^Run the session/);
    tick(1);
    assert.match(ui.selected()!, /^Today's call/);
  } finally {
    ui.cleanup();
  }
});

test("the pause button stops it, and play resumes with the time that was left", async (t) => {
  const tick = useMockClock(t);
  const ui = await mount();
  try {
    tick(2000);
    assert.equal(ui.pause().getAttribute("aria-label"), "Pause slideshow");
    act(() => ui.pause().click());
    assert.equal(ui.pause().getAttribute("aria-label"), "Play slideshow");
    tick(SHOWCASE_SLIDE_MS * 3);
    assert.match(ui.selected()!, /^Today's call/, "stays put while paused");
    act(() => ui.pause().click());
    tick(SHOWCASE_SLIDE_MS - 2000 - 1);
    assert.match(ui.selected()!, /^Today's call/);
    tick(1);
    assert.match(ui.selected()!, /^Your fight camp/);
  } finally {
    ui.cleanup();
  }
});

test("arrow keys move between screens, and only the shown screen has alt text", async (t) => {
  useMockClock(t);
  const ui = await mount();
  try {
    const first = ui.tab("Today's call");
    act(() => first.focus());
    act(() => { first.dispatchEvent(new window.KeyboardEvent("keydown", { key: "ArrowDown", bubbles: true })); });
    assert.match(ui.selected()!, /^Your fight camp/);
    assert.equal(document.activeElement, ui.tab("Your fight camp"));
    act(() => { document.activeElement!.dispatchEvent(new window.KeyboardEvent("keydown", { key: "End", bubbles: true })); });
    assert.match(ui.selected()!, /^Run the session/);
    const alts = Array.from(ui.container.querySelectorAll("img")).map((image) => image.getAttribute("alt"));
    assert.deepEqual(alts, ["", "", "Unlxck app screen: Run the session"]);
  } finally {
    ui.cleanup();
  }
});
