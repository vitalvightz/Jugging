import test from "node:test";
import assert from "node:assert/strict";
import { window } from "./test-dom";
import { act } from "react";
import { createRoot } from "react-dom/client";
import { renderToStaticMarkup } from "react-dom/server";
import anatomyAliases from "@/lib/body-map-aliases.generated.json";
import { BodyMap, RegionThumbnail, injuryOpeningView, type BodyMapSide } from "./body-map";

test("head has a visible selectable target in both views and anatomy layers", async () => {
  const host = document.createElement("div"); document.body.appendChild(host);
  const root = createRoot(host); const chosen: string[] = [];
  const render = (side: BodyMapSide) => root.render(<BodyMap side={side} selections={[]}
    onSideChange={render} onZoneSelect={(zone) => chosen.push(zone)} />);
  try {
    for (const side of ["front", "back"] as const) {
      await act(async () => render(side));
      for (const layer of ["Muscles", "Joints & bones"]) {
        const toggle = Array.from(host.querySelectorAll("button")).find((button) => button.textContent === layer);
        assert.ok(toggle); await act(async () => toggle.click());
        const head = host.querySelector('[aria-label="Head / Neck"]'); assert.ok(head);
        assert.ok(head.querySelector('path.body-map-zone'));
        await act(async () => head.dispatchEvent(new window.KeyboardEvent("keydown", { key: "Enter", bubbles: true })));
      }
    }
    assert.deepEqual(chosen, ["head", "head", "head", "head"]);
  } finally { await act(async () => root.unmount()); host.remove(); }
});

test("thigh taps select the precise side even with an existing knee injury", async () => {
  const host = document.createElement("div");
  document.body.appendChild(host);
  const root = createRoot(host);
  const chosen: string[] = [];
  const render = (side: BodyMapSide) => root.render(
    <BodyMap side={side} selections={[{ zone: "r_knee", label: "Right knee", severity: "low" }]}
      onZoneSelect={(zone) => chosen.push(zone)} onSideChange={render} />,
  );
  try {
    await act(async () => render("front"));
    assert.equal(host.querySelectorAll("svg").length, 1);
    const quad = host.querySelector('[aria-label="Left quad"]');
    assert.ok(quad);
    await act(async () => quad.dispatchEvent(new window.MouseEvent("click", { bubbles: true })));
    await act(async () => quad.dispatchEvent(new window.KeyboardEvent("keydown", { key: "Enter", bubbles: true })));
    assert.deepEqual(chosen, ["l_quad", "l_quad"]);
    assert.equal(host.querySelector('[aria-label="Right knee"]')?.getAttribute("aria-pressed"), "true");
    const back = Array.from(host.querySelectorAll("button")).find((b) => b.textContent === "Back");
    assert.ok(back);
    await act(async () => back.click());
    assert.equal(host.querySelector("svg")?.getAttribute("aria-label"), "back body map for injury selection");
    const hamstring = host.querySelector('[aria-label="Left hamstring"]');
    assert.ok(hamstring);
    await act(async () => hamstring.dispatchEvent(new window.MouseEvent("click", { bubbles: true })));
    assert.deepEqual(chosen, ["l_quad", "l_quad", "l_ham"]);
    assert.equal(host.querySelector(".body-map-refine"), null);
  } finally {
    await act(async () => root.unmount());
    host.remove();
  }
});

test("anatomy switch exposes joint markers and leaves saved muscles visible", async () => {
  const host = document.createElement("div");
  document.body.appendChild(host);
  const root = createRoot(host);
  const chosen: string[] = [];
  const button = (label: string) => {
    const found = Array.from(host.querySelectorAll("button")).find((entry) => entry.textContent === label);
    assert.ok(found, label);
    return found;
  };
  try {
    await act(async () => root.render(<BodyMap side="front" selections={[{ zone: "l_quad", label: "Left quad" }]}
      onZoneSelect={(key) => chosen.push(key)} onSideChange={() => {}} />));
    assert.equal(button("Muscles").getAttribute("aria-pressed"), "true");
    assert.equal(host.querySelector('[aria-label="Left knee"]'), null);
    await act(async () => button("Joints & bones").click());
    assert.equal(button("Joints & bones").getAttribute("aria-pressed"), "true");
    assert.equal(host.querySelector('[aria-label="Left quad"]')?.getAttribute("aria-pressed"), "true");
    assert.equal(host.querySelector('[aria-label="Right quad"]'), null);
    assert.ok(host.querySelector('[aria-label="Ribs"]'));
    assert.ok(host.querySelector('[aria-label="Left hand"]'));
    const knee = host.querySelector('[aria-label="Left knee"]');
    assert.ok(knee);
    assert.ok(knee.querySelector(".body-map-zone-joint"));
    await act(async () => knee.dispatchEvent(new window.KeyboardEvent("keydown", { key: " ", bubbles: true })));
    assert.deepEqual(chosen, ["l_knee"]);
    await act(async () => button("Muscles").click());
    assert.equal(host.querySelector('[aria-label="Left knee"]'), null);
    assert.deepEqual(chosen, ["l_knee"]);
  } finally {
    await act(async () => root.unmount());
    host.remove();
  }
});

test("every selectable region supplies its own thumbnail highlight with matching orientation", async () => {
  const host = document.createElement("div");
  const root = createRoot(host);
  try {
    for (const side of ["front", "back"] as const) {
      await act(async () => root.render(<BodyMap side={side} selections={[]}
        onZoneSelect={() => {}} onSideChange={() => {}} />));
      for (const layer of ["Muscles", "Joints & bones"]) {
        const toggle = Array.from(host.querySelectorAll("button")).find(button => button.textContent === layer);
        assert.ok(toggle);
        await act(async () => toggle.click());
        for (const button of host.querySelectorAll(".body-map-zone-group")) {
          const area = button.getAttribute("aria-label")!;
          const path = button.querySelector("path");
          assert.ok(path, area);
          assert.ok(path.getAttribute("d"), area);
          const image = document.createElement("div");
          image.innerHTML = renderToStaticMarkup(<RegionThumbnail area={area} />);
          assert.equal(image.querySelector(".anatomy-highlight")?.getAttribute("d"), path.getAttribute("d"), area);
          if (side === "front" || /hamstring|Achilles|glute|calf|tricep/i.test(area)) {
            assert.equal(image.querySelector(".anatomy-highlight")?.getAttribute("transform"), path.getAttribute("transform"), area);
          }
        }
      }
    }
  } finally { await act(async () => root.unmount()); }
});

test("editing opens on the recorded anatomical aspect", () => {
  assert.equal(injuryOpeningView("Left shoulder"), "left");
  assert.equal(injuryOpeningView("Right hip"), "right");
  assert.equal(injuryOpeningView("Left Achilles"), "back");
  assert.equal(injuryOpeningView("Original note", "hamstring", "right"), "back");
  assert.equal(injuryOpeningView("Chest"), "front");
});

test("injury aliases highlight drawn sections while preserving laterality", () => {
  const host = document.createElement("div");
  const paths = (area: string, location?: string, laterality?: string) => {
    host.innerHTML = renderToStaticMarkup(<RegionThumbnail area={area} location={location} laterality={laterality} />);
    return [...host.querySelectorAll(".anatomy-highlight")].map(path => [
      path.getAttribute("d"), path.getAttribute("transform"),
    ]);
  };
  assert.deepEqual(paths("Internal obliques"), paths("Core"));
  assert.deepEqual(paths("Left thumb"), paths("Left hand"));
  assert.deepEqual(paths("Old note", "quads", "right"), paths("Right quad"));
  assert.deepEqual(paths("hammy"), [...paths("Left hamstring"), ...paths("Right hamstring")]);
  assert.equal(paths("Left arm").length, 3);
  assert.deepEqual(paths("Unrecognised wording"), []);
  for (const [location, aliases] of Object.entries(anatomyAliases)) {
    assert.ok(paths("", location).length, location);
    for (const alias of aliases) assert.ok(paths(alias).length, `${location}: ${alias}`);
  }
});
