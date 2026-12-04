import test from "node:test";
import assert from "node:assert/strict";

import messages from "@/messages/en.json";

// Public landing (logged-out homepage) copy guards. The copy itself lives in
// the `PublicHome` message namespace; these tests hold the positioning and the
// safety rules (see also lib/safety-copy.ts) against the English source:
// - Aspiration in the headlines, proof in the descriptions: training that
//   adapts, for coach-led or self-built training alike, and for fighters with
//   or without a fight booked. The headline keeps the "Lxcked in." brand line.
// - No medical overpromise: never imply diagnosis, injury prevention, medical
//   clearance, or guaranteed performance.
const copy = messages.PublicHome;

test("the hero kicker names who it is for", () => {
  for (const sport of ["Boxing", "MMA", "Muay Thai", "Kickboxing"]) {
    assert.ok(copy.heroKicker.includes(sport), `hero kicker should name ${sport}`);
  }
});

test("the hero lead backs the aspiration with the adaptive proof", () => {
  const lead = copy.lead.toLowerCase();
  for (const signal of ["adapts", "sleep", "soreness", "sparring"]) {
    assert.ok(lead.includes(signal), `hero lead should name ${signal}`);
  }
});

test("the call to action stays broad, not camp-only", () => {
  assert.equal(copy.getStarted, "Start training");
});

test("the landing works alongside a coach without promising coach accounts", () => {
  for (const [key, value] of Object.entries(copy)) {
    const text = value.toLowerCase();
    for (const term of ["coach account", "team management", "manage your athletes", "roster"]) {
      assert.ok(!text.includes(term), `PublicHome.${key} must not advertise coach tooling: ${value}`);
    }
  }
});

test("the headline stays the brand line and the search title says what it is", () => {
  assert.equal(copy.heroTitle, `${copy.heroLine1} ${copy.heroLine2}`);
  assert.equal(copy.heroLine2, "Lxcked in.", "the brand line carries the X animation");
  assert.ok(copy.searchTitle.startsWith("UNLXCK | "));
  assert.ok(copy.searchTitle.toLowerCase().includes("boxing"), "search title should carry what people search for");
});

test("the product preview shows a concrete adapted session with a reason", () => {
  assert.ok(copy.tagReduced.length > 0, "preview should show a reduced block");
  assert.ok(copy.tagAdded.length > 0, "preview should show an added block");
  assert.ok(copy.tagUnchanged.length > 0, "preview should label the unchanged block");
  assert.ok(copy.reasonText.length > 0, "preview should give a reason");
  assert.ok(copy.example.length > 0, "preview must be labelled as an example");
});

test("the pillars carry concrete proof, including both ways to train", () => {
  const bodies = [copy.benefit1Body, copy.benefit2Body, copy.benefit3Body, copy.benefit4Body].join(" ").toLowerCase();
  for (const capability of ["drills", "track your training", "sparring", "fight iq", "coach's programme", "pdf", "word file", "screenshot", "build your own"]) {
    assert.ok(bodies.includes(capability), `benefits should cover "${capability}"`);
  }
});

test("the Today preview explains check-in adjustments and shows what changed", () => {
  const lead = copy.previewLead.toLowerCase();
  for (const capability of ["check in", "planned session", "adjusts to match", "what changed and why"]) {
    assert.ok(lead.includes(capability), `preview lead should cover "${capability}"`);
  }
});

test("each pillar stays a short, scannable line", () => {
  for (const index of [1, 2, 3, 4]) {
    const body = copy[`benefit${index}Body` as keyof typeof copy];
    assert.ok(body.length <= 90, `benefit${index}Body should fit about two lines on a phone: ${body}`);
  }
});

test("the closing repeats the potential promise", () => {
  assert.ok(copy.finalTitle.toLowerCase().includes("potential"));
  assert.ok(copy.finalLead.length > 0, "closing should have its supporting line");
});

test("no landing copy overpromises medical safety or guaranteed performance", () => {
  const forbidden = ["injury-free", "keeps you safe", "prevent injur", "guarantee", "diagnos"];
  for (const [key, value] of Object.entries(copy)) {
    const text = value.toLowerCase();
    for (const term of forbidden) {
      assert.ok(!text.includes(term), `PublicHome.${key} must not claim "${term}": ${value}`);
    }
  }
});
