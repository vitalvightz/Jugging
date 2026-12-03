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
    arrow: (name: string) => container.querySelector<HTMLButtonElement>(`button[aria-label="${name}"]`)!,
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

test("the arrows go back and forth, wrap around, and give each screen its full time", async (t) => {
  const tick = useMockClock(t);
  const ui = await mount();
  try {
    act(() => ui.arrow("Previous screen").click());
    assert.match(ui.selected()!, /^Run the session/, "back from the first wraps to the last");
    act(() => ui.arrow("Next screen").click());
    assert.match(ui.selected()!, /^Today's call/);
    tick(SHOWCASE_SLIDE_MS - 1000);
    act(() => ui.arrow("Next screen").click());
    assert.match(ui.selected()!, /^Your fight camp/);
    tick(SHOWCASE_SLIDE_MS - 1);
    assert.match(ui.selected()!, /^Your fight camp/);
    tick(1);
    assert.match(ui.selected()!, /^Run the session/, "keeps playing after a manual move");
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

test("dragging the phone holds the slideshow, shows the next screen, and a long enough swipe moves to it", async (t) => {
  const tick = useMockClock(t);
  const ui = await mount();
  try {
    const phone = ui.container.querySelector<HTMLElement>(".public-showcase-phone")!;
    // jsdom has no PointerEvent: give a MouseEvent the pointer fields React reads.
    const pointer = (type: string, clientX: number, { pointerType = "touch", button = 0 } = {}) =>
      act(() => {
        const event = new window.MouseEvent(type, { bubbles: true, clientX, button });
        Object.defineProperties(event, { pointerType: { value: pointerType }, pointerId: { value: 1 } });
        phone.dispatchEvent(event);
      });
    const captured: number[] = [];
    phone.setPointerCapture = (id: number) => { captured.push(id); };

    pointer("pointerdown", 200, { pointerType: "mouse", button: 2 });
    pointer("pointermove", 100, { pointerType: "mouse", button: 2 });
    assert.equal(phone.dataset.dragging, undefined, "a right-button drag is ignored");
    pointer("pointerup", 100, { pointerType: "mouse", button: 2 });
    assert.match(ui.selected()!, /^Today's call/);
    assert.deepEqual(captured, []);

    pointer("pointerdown", 200);
    assert.deepEqual(captured, [1], "the phone keeps the pointer while dragging");
    pointer("pointermove", 180);
    assert.equal(phone.dataset.dragging, "true");
    assert.equal(ui.container.querySelector("img[data-peek]")?.getAttribute("src"), "/showcase/plan.webp", "dragging left shows the next screen");
    tick(SHOWCASE_SLIDE_MS * 2);
    assert.match(ui.selected()!, /^Today's call/, "held while the finger is down");
    pointer("pointerup", 180);
    assert.match(ui.selected()!, /^Today's call/, "a short drag springs back");
    assert.equal(phone.dataset.dragging, undefined);

    pointer("pointerdown", 100);
    pointer("pointermove", 160);
    assert.equal(ui.container.querySelector("img[data-peek]")?.getAttribute("src"), "/showcase/timer.webp", "dragging right shows the previous screen");
    pointer("pointerup", 160);
    assert.match(ui.selected()!, /^Run the session/);

    pointer("pointerdown", 200, { pointerType: "mouse" });
    pointer("pointermove", 120, { pointerType: "mouse" });
    pointer("pointerup", 120, { pointerType: "mouse" });
    assert.match(ui.selected()!, /^Today's call/, "a mouse drag works too; left goes forward and wraps");
  } finally {
    ui.cleanup();
  }
});
