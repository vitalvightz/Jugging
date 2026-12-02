import assert from "node:assert/strict";
import test from "node:test";

import { answeredToday, appendToday, areaLabel, athleteDay, improvementLine, lastSet, localDay, runSignature, setName, setProgress, shouldRest, summariseAreas, summaryOutcome, validAnswers, currentSetKeys, setMarkers, verdict, setTakeaway, questionTag, shuffleForRun, newRunSeed } from "./fight-iq-practice.ts";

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

test("a log from yesterday starts fresh instead of carrying over", () => {
  assert.deepEqual(appendToday({ day: "2026-11-30", keys: ["a", "b"], seen: 2 }, "2026-12-01", "c"), { day: "2026-12-01", keys: ["c"] });
  assert.deepEqual(appendToday({ day: "2026-12-01", keys: ["a"] }, "2026-12-01", "b"), { day: "2026-12-01", keys: ["a", "b"] });
});

test("a finished set's summary stays dismissed after Keep going", () => {
  const five = ["a", "b", "c", "d", "e"];
  assert.equal(shouldRest({ day: "d", keys: five }, "d"), true);
  assert.equal(shouldRest({ day: "d", keys: five, seen: 5 }, "d"), false);
  assert.equal(shouldRest({ day: "d", keys: five.slice(0, 4) }, "d"), false);
  assert.equal(shouldRest({ day: "yesterday", keys: five }, "d"), false);
});

test("the day follows the athlete's timezone, falling back to the device", () => {
  const now = new Date("2026-12-01T23:30:00Z");
  assert.equal(athleteDay("Europe/London", now), "2026-12-01");
  assert.equal(athleteDay("Asia/Tokyo", now), "2026-12-02");
  assert.equal(athleteDay("America/Los_Angeles", now), "2026-12-01");
  assert.equal(athleteDay("Not/AZone", now), localDay(now));
  assert.equal(athleteDay("", now), localDay(now));
});

test("saved answers that no longer match an option are dropped", () => {
  const questions = [{ key: "a", options: ["x", "y", "z"] }, { key: "b", options: ["x", "y", "z"] }];
  assert.deepEqual(validAnswers({ a: "y", b: "old wording", c: "x", d: 3 }, questions), { a: "y" });
});

test("runs are compared only on the same question set", () => {
  const signature = runSignature("style", ["a", "b"]);
  assert.equal(improvementLine(5, 7, signature, { correct: 3, total: 7, signature }), "Up 2 on your last run.");
  assert.equal(improvementLine(3, 7, signature, { correct: 5, total: 7, signature }), "2 fewer than your last run.");
  assert.equal(improvementLine(5, 7, signature, { correct: 5, total: 7, signature }), "Same as your last run.");
  assert.equal(improvementLine(5, 7, signature, { correct: 3, total: 7, signature: runSignature("style", ["b", "a"]) }), null);
  assert.equal(improvementLine(5, 7, signature, { correct: 3, total: 7 }), null);
  assert.equal(improvementLine(5, 7, signature, null), null);
});

test("the summary only shows a tick for half or better", () => {
  assert.equal(summaryOutcome(3, 5), "correct");
  assert.equal(summaryOutcome(2, 5), "ready");
  assert.equal(summaryOutcome(0, 30), "ready");
  assert.equal(summaryOutcome(0, 0), "ready");
});

test("the set's five markers fill in as answers land", () => {
  assert.deepEqual(currentSetKeys(["a", "b", "c", "d", "e", "f"], "g"), ["f"]);
  assert.deepEqual(currentSetKeys(["a", "b", "c", "d", "e"], "e"), ["a", "b", "c", "d", "e"]);
  assert.deepEqual(currentSetKeys(["a", "b"], "c"), ["a", "b"]);
  assert.deepEqual(setMarkers(["a", "b"], { a: true, b: false }), ["correct", "incorrect", "current", "upcoming", "upcoming"]);
  assert.deepEqual(setMarkers(["a", "b", "c", "d", "e"], { a: true, b: true, c: true, d: true, e: false }),
    ["correct", "correct", "correct", "correct", "incorrect"]);
});

test("verdicts vary across a set and the Watch keeps its line", () => {
  assert.equal(verdict(true), "Sharp read.");
  assert.equal(verdict(false), "Read. Adapt.");
  const set = [0, 1, 2, 3, 4].map(turn => verdict(true, turn));
  assert.equal(new Set(set).size, 5);
  assert.equal(new Set([0, 1, 2, 3, 4].map(turn => verdict(false, turn))).size, 5);
});

test("the takeaway comes from the first miss, or the last question on a clean set", () => {
  const qs = [{ key: "a", takeaway: "A" }, { key: "b", takeaway: "B" }, { key: "c", takeaway: "C" }];
  assert.deepEqual(setTakeaway(qs, { a: true, b: false, c: false }), { takeaway: "B", missed: true });
  assert.deepEqual(setTakeaway(qs, { a: true, b: true, c: true }), { takeaway: "C", missed: false });
  assert.equal(setTakeaway([], {}), null);
});

test("question tags read as words, never internal keys", () => {
  assert.deepEqual(questionTag("cross_sport.generic.012"), { sport: "Combat", style: "All styles", number: "012" });
  assert.deepEqual(questionTag("boxing.distance_striker.001"), { sport: "boxing", style: "distance striker", number: "001" });
  assert.deepEqual(questionTag("mma.pressure_fighter.004"), { sport: "MMA", style: "pressure fighter", number: "004" });
});

test("each run shuffles the questions, and the same run keeps its order", () => {
  const keys = Array.from({ length: 30 }, (_, i) => ({ key: `q${String(i).padStart(2, "0")}` }));
  const first = shuffleForRun(keys, 1);
  assert.deepEqual(shuffleForRun(keys, 1), first);
  assert.notDeepEqual(shuffleForRun(keys, 2), first);
  assert.notDeepEqual(first, keys);
  assert.deepEqual(first.map(q => q.key).sort(), keys.map(q => q.key));
  const seed = newRunSeed();
  assert.ok(Number.isInteger(seed) && seed >= 0 && seed < 2 ** 32);
});

test("a replay's order survives a reload", () => {
  const served = Array.from({ length: 30 }, (_, i) => ({ key: `q${String(i).padStart(2, "0")}` }));
  const firstRun = shuffleForRun(served, 1);
  // Run it back reshuffles the on-screen (already shuffled) list; a reload
  // reshuffles the served list. Both must give the same order for the new seed.
  const replay = shuffleForRun(firstRun, 2);
  const afterReload = shuffleForRun(served, 2);
  assert.deepEqual(afterReload, replay);
});
