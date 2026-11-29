import assert from "node:assert/strict";
import test from "node:test";
import "../test-dom";
import { act } from "react";
import { createRoot } from "react-dom/client";
import { renderToStaticMarkup } from "react-dom/server";

import { UNLOCK_TIMELINE, UNLXCK_SHACKLE_HINGE } from "@/lib/brand/unlxck-mark";
import { UnlxckMark } from "./unlxck-mark";

const OPEN = `rotate(11.88 ${UNLXCK_SHACKLE_HINGE.x} ${UNLXCK_SHACKLE_HINGE.y})`;
const wait = (ms: number) => act(async () => { await new Promise((resolve) => setTimeout(resolve, ms)); });

function setReducedMotion(reduce: boolean) {
  const original = window.matchMedia;
  const set = (value: typeof window.matchMedia) => Object.defineProperty(window, "matchMedia", { configurable: true, writable: true, value });
  set(((query: string) => ({ ...original(query), matches: reduce && query.includes("reduce") })) as typeof window.matchMedia);
  return () => { set(original); };
}

function stubVibrate() {
  const pulses: number[] = [];
  Object.defineProperty(navigator, "vibrate", { configurable: true, value: (ms: number) => { pulses.push(ms); return true; } });
  return { pulses, restore: () => { delete (navigator as { vibrate?: unknown }).vibrate; } };
}

async function mount(element: React.ReactElement) {
  const container = document.createElement("div");
  document.body.appendChild(container);
  const root = createRoot(container);
  await act(async () => root.render(element));
  return {
    shackle: () => container.querySelectorAll("path")[1],
    svg: () => container.querySelector("svg")!,
    render: (next: React.ReactElement) => act(async () => root.render(next)),
    cleanup: () => { act(() => root.unmount()); container.remove(); },
  };
}

test("the mark is decorative by default, themed by currentColor, and named when titled", () => {
  const decorative = renderToStaticMarkup(<UnlxckMark />);
  assert.match(decorative, /aria-hidden="true"/);
  assert.match(decorative, /fill="currentColor"/);
  assert.match(decorative, /viewBox="0 0 120 120"/);
  assert.match(decorative, /data-state="locked"/);
  assert.match(decorative, /width="1em"/);
  assert.match(renderToStaticMarkup(<UnlxckMark size={24} />), /width="24" height="24"/);
  const named = renderToStaticMarkup(<UnlxckMark title="UNLXCK" />);
  assert.match(named, /role="img"/);
  assert.match(named, /<title>UNLXCK<\/title>/);
  assert.doesNotMatch(named, /aria-hidden/);
});

test("a static unlocked mark draws the same shackle rotated open", () => {
  const html = renderToStaticMarkup(<UnlxckMark unlocked />);
  assert.match(html, /data-state="unlocked"/);
  assert.ok(html.includes(`transform="${OPEN}"`));
});

test("unlocking plays the motion, fires release once, and vibrates once", async () => {
  const restoreMotion = setReducedMotion(false);
  const vibrate = stubVibrate();
  const order: string[] = [];
  const ui = await mount(<UnlxckMark haptics />);
  try {
    assert.equal(ui.shackle().getAttribute("transform"), null);
    await ui.render(<UnlxckMark unlocked animate haptics duration={600} delayMs={500} onRelease={() => order.push("release")} />);
    assert.equal(ui.svg().dataset.state, "unlocked");
    assert.deepEqual(order, []);
    await wait(250);
    assert.equal(ui.shackle().getAttribute("transform"), null);
    assert.deepEqual(order, []);
    assert.deepEqual(vibrate.pulses, []);
    await wait(1000);
    assert.deepEqual(order, ["release"]);
    assert.deepEqual(vibrate.pulses, [18]);
    assert.equal(ui.shackle().getAttribute("transform"), OPEN);
  } finally {
    ui.cleanup();
    vibrate.restore();
    restoreMotion();
  }
});

test("with reduced motion the shackle jumps open with no haptics", async () => {
  const restoreMotion = setReducedMotion(true);
  const vibrate = stubVibrate();
  const ui = await mount(<UnlxckMark unlocked animate haptics delayMs={500} />);
  try {
    assert.equal(ui.shackle().getAttribute("transform"), OPEN);
    await wait(UNLOCK_TIMELINE.durationMs);
    assert.deepEqual(vibrate.pulses, []);
  } finally {
    ui.cleanup();
    vibrate.restore();
    restoreMotion();
  }
});
