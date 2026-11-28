import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import "./test-dom";
import { act } from "react";
import { createRoot } from "react-dom/client";
import { ExerciseMediaProvider } from "./exercise-demo";
import { ExerciseLogProvider } from "./exercise-log";
import { ExerciseRow } from "./structured-plan-renderer";
import type { ExerciseMedia, StructuredBlock } from "@/lib/types";
import pathways from "../../data/rehab_pathways.json";

// Exported by the real Today API; numeric prescriptions are never re-created here.
const fixtures = JSON.parse(readFileSync("e2e/fixtures/rehab-today.json", "utf8"));
const load: StructuredBlock = fixtures.achilles.view.live_prescription.session.blocks[0];
const restore: StructuredBlock = fixtures.chest.view.live_prescription.session.blocks[0];
const demo: ExerciseMedia = { provider: "youtube", video_id: "AAAAAAAAAAA", start_s: 0, source: "curated" };
const bankFixtures = JSON.parse(readFileSync("e2e/fixtures/rehab-bank-publication.json", "utf8"));
const shoulderBruise = pathways.profiles.find(profile => profile.policy_id === "shoulder_contusion")!.prescriptions
  .find(prescription => prescription.drill_id === "shoulder_contusion_recovery_support")!;

async function open(block: StructuredBlock, media: ExerciseMedia | null, running = false) {
  const container = document.createElement("div"); document.body.append(container);
  const root = createRoot(container);
  await act(async () => root.render(<ExerciseMediaProvider media={media ? { [`exercise:${block.exercise_key}`]: media } : {}}>
    <ExerciseLogProvider logging={running ? { logs: {}, save: async () => {}, painReasonAllowed: false } : null}>
      <ExerciseRow block={block} open detail="sheet" onToggle={() => {}} />
    </ExerciseLogProvider>
  </ExerciseMediaProvider>));
  return { sheet: document.querySelector('[role="dialog"]')!, cleanup() { act(() => root.unmount()); container.remove(); } };
}

for (const [pilot, block] of Object.entries(fixtures.pilot_blocks) as Array<[string, StructuredBlock & { instructions: string }]>) {
  test(`${pilot} shows short directions with the prescribed dose and stop cue`, async () => {
    const { sheet, cleanup } = await open(block, demo);
    try {
      const how = sheet.querySelector(".rehab-guide-how")!.textContent!;
      assert.ok(how.split(/\s+/).length <= 30);
      assert.ok(!sheet.textContent!.includes(block.instructions));
      const dose = sheet.querySelector(".rehab-guide-dose")!.textContent!;
      assert.ok(dose.includes(`${block.sets} set`) && dose.includes(`${block.reps} reps`));
      assert.equal(sheet.querySelectorAll(".rehab-guide-stop").length, 1);
      assert.doesNotMatch(sheet.textContent!, /Stop if Once daily/);
      assert.doesNotMatch(sheet.textContent!, /mandatory_restrictions|automatic_increase/);
      assert.equal(sheet.querySelectorAll("form").length, 0);
    } finally { cleanup(); }
  });
}

test("shoulder bruise has one stop cue and keeps urgent help outside Safety details", async () => {
  const { sheet, cleanup } = await open({
    block_type: "rehab", block_id: "shoulder-bruise", rehab_drill_id: shoulderBruise.drill_id,
    display_name: "Shoulder contusion protection guidance", dose: {}, drill_snapshot: { equipment: [] },
    instructions: shoulderBruise.instructions, stop_rules: shoulderBruise.stop_when,
    frequency: shoulderBruise.frequency, source_references: shoulderBruise.sources,
  }, null);
  try {
    const details = sheet.querySelector<HTMLDetailsElement>(".rehab-guide-details")!;
    assert.equal(details.open, false);
    assert.match(sheet.querySelector(".rehab-guide-pace")!.textContent!, /Self-paced/);
    assert.match(sheet.querySelector(".rehab-guide-how")!.textContent!, /Follow sling limits/);
    assert.equal(sheet.querySelectorAll(".rehab-guide-stop").length, 1);
    assert.match(sheet.querySelector(".rehab-guide-warning")!.textContent!, /Get urgent help.*tight swelling/);
    assert.equal(sheet.querySelector(".rehab-guide-warning")!.closest("details"), null);
    assert.equal(sheet.querySelectorAll("ul:not(details ul), ol").length, 0);
    assert.match(details.textContent!, /expanding lump or hematoma/);
    assert.equal(details.querySelectorAll("a").length, shoulderBruise.sources.length);
  } finally { cleanup(); }
});

for (const running of [false, true]) {
  test(`actual Today LOAD prescription and demo remain available with running=${running}`, async () => {
    const { sheet, cleanup } = await open(load, demo, running);
    try {
      assert.match(sheet.querySelector(".rehab-guide-dose")!.textContent!, /1 set.*10 reps/);
      assert.match(sheet.textContent!, /stable support/i);
      assert.match(sheet.textContent!, /Bodyweight only/);
      assert.match(sheet.textContent!, /Floor level only/);
      assert.match(sheet.textContent!, /No speed, bouncing, hopping or automatic progression/);
      assert.doesNotMatch(sheet.textContent!, /does not provide training or contact clearance/);
      // The plan's shared player leads the guide, outside any disclosure.
      assert.ok(sheet.querySelector('.rehab-guide-demo .ex-demo'));
      assert.match(sheet.innerHTML, /AAAAAAAAAAA/);
      // Completion is still owned by Today, never a new clinical-clearance button.
      assert.doesNotMatch(sheet.textContent!, /Approve|Unlock/);
    } finally { cleanup(); }
  });
}

for (const media of [null, { ...demo, video_id: "invalid" }]) {
  test(`missing or invalid demo leaves approved self-paced instructions usable: ${media?.video_id ?? "missing"}`, async () => {
    const { sheet, cleanup } = await open(restore, media);
    try {
      assert.match(sheet.textContent!, /Self-paced/);
      assert.match(sheet.textContent!, /No forced stretches/);
      assert.doesNotMatch(sheet.textContent!, /Demo not assigned|Demo video/);
      assert.ok(sheet.querySelector('[aria-label="How to perform"]'));
      assert.equal(sheet.querySelector("iframe, .ex-demo"), null);
      assert.equal(sheet.querySelector(".sp-block-stats"), null);
      assert.doesNotMatch(sheet.textContent!, /\b\d+ (sets?|reps?|seconds?|kg)\b|ResistanceBodyweight/);
    } finally { cleanup(); }
  });
}

for (const [pilot, fixture] of Object.entries(bankFixtures) as Array<[string, typeof fixtures.achilles]>) {
  test(`${pilot}: newly classified bank prescription uses the shared player without fabricated numbers`, async () => {
    const block: StructuredBlock = fixture.view.live_prescription.session.blocks[0];
    const { sheet, cleanup } = await open(block, null);
    try {
      assert.ok(sheet.textContent!.includes(block.display_name!));
      if (Object.keys(block.dose ?? {}).length === 0) {
        assert.match(sheet.textContent!, /Self-paced/);
        assert.equal(sheet.querySelector(".sp-block-stats"), null);
      } else {
        assert.match(sheet.querySelector(".rehab-guide-dose")!.textContent!, /10s hold.*10 reps/);
        assert.doesNotMatch(sheet.textContent!, /Self-paced/);
      }
      assert.doesNotMatch(sheet.textContent!, /Demo not assigned|Demo video/);
      assert.ok(sheet.querySelector(".rehab-guide-how p"));
      assert.equal(sheet.querySelectorAll("form").length, 0);
    } finally { cleanup(); }
  });
}
