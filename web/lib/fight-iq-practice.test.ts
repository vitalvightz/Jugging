import assert from "node:assert/strict";
import test from "node:test";

import { answeredToday, areaLabel, lastSet, localDay, setName, setProgress, summariseAreas } from "./fight-iq-practice.ts";

const questions = [
  { key: "a1", category: "range_management" },
  { key: "a2", category: "range_management" },
  { key: "b1", category: "pace_management" },
  { key: "b2", category: "pace_management" },
  { key: "c1", category: "counter_timing" },
];

test("areas read as plain words", () => {
  assert.equal(areaLabel("pace_management"), "Pace management");
  assert.equal(areaLabel(""), "General");
});

test("accuracy per area uses counts and ranks the best first", () => {
  const summary = summariseAreas(questions, { a1: true, a2: true, b1: true, b2: false, c1: false });
  assert.deepEqual(summary.areas.map(area => [area.label, area.correct, area.answered]), [
    ["Range management", 2, 2],
    ["Pace management", 1, 2],
    ["Counter timing", 0, 1],
  ]);
  assert.equal(summary.best?.label, "Range management");
  // Counter timing has a single answer: too few to call it a weakness.
  assert.equal(summary.workOn?.label, "Pace management");
});

test("no work-on area when every ranked area is level", () => {
  const summary = summariseAreas(questions, { a1: true, a2: true, b1: true, b2: true });
  assert.equal(summary.best?.label, "Pace management");
  assert.equal(summary.workOn, null);
});

test("nothing is ranked from single answers", () => {
  const summary = summariseAreas(questions, { a1: true, b1: false });
  assert.equal(summary.best, null);
  assert.equal(summary.workOn, null);
  assert.equal(summary.areas.length, 2);
});

test("the daily count resets on a new day and the first five are today's set", () => {
  assert.deepEqual(answeredToday({ day: "2026-12-01", keys: ["a", "b"] }, "2026-12-01"), ["a", "b"]);
  assert.deepEqual(answeredToday({ day: "2026-11-30", keys: ["a"] }, "2026-12-01"), []);
  assert.equal(setName(0), "Today's set");
  assert.equal(setName(4), "Today's set");
  assert.equal(setName(5), "Bonus set");
  assert.equal(localDay(new Date(2026, 0, 9, 23, 30)), "2026-01-09");
});

test("set progress survives a reload because it comes from today's answers", () => {
  const keys = ["q1", "q2", "q3"];
  assert.deepEqual(setProgress(keys, "q4"), { name: "Today's set", position: 4, complete: false });
  assert.deepEqual(setProgress([...keys, "q4", "q5"], "q5"), { name: "Today's set", position: 5, complete: true });
  assert.deepEqual(setProgress([...keys, "q4", "q5"], "q6"), { name: "Bonus set", position: 1, complete: false });
  assert.deepEqual(lastSet(["q1", "q2", "q3", "q4", "q5", "q6"]), ["q6"]);
  assert.deepEqual(lastSet(["q1", "q2", "q3", "q4", "q5"]), ["q1", "q2", "q3", "q4", "q5"]);
});
