import test from "node:test";
import assert from "node:assert/strict";

import { messages } from "@/i18n/messages";

// Public landing (logged-out homepage) copy guards. The copy itself lives in
// the `PublicHome` message namespace; these tests hold the positioning and the
// safety rules (see also lib/safety-copy.ts) against the English source:
// - The page sells the outcome: fight-camp training that adapts, for coach-led
//   or self-built training alike. The headline stays the brand line.
// - No medical overpromise: never imply diagnosis, injury prevention, medical
//   clearance, or guaranteed performance.
const copy = messages.en.PublicHome;

test("the hero kicker names who it is for", () => {
  for (const sport of ["Boxing", "MMA", "Muay Thai", "Kickboxing"]) {
    assert.ok(copy.heroKicker.includes(sport), `hero kicker should name ${sport}`);
  }
});

test("the hero lead sells the adaptive outcome and both ways to train", () => {
  const lead = copy.lead.toLowerCase();
  for (const signal of ["sleep", "soreness", "sparring"]) {
    assert.ok(lead.includes(signal), `hero lead should name ${signal}`);
  }
  assert.ok(lead.includes("coach's plan"), "hero lead should cover following a coach's plan");
  assert.ok(lead.includes("build your own"), "hero lead should cover building your own");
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

test("the benefits section covers what the tour doesn't show", () => {
  const bodies = [copy.benefit1Body, copy.benefit2Body, copy.benefit3Body].join(" ").toLowerCase();
  for (const capability of ["fight date", "your own sessions", "pdf", "screenshot", "rehab", "add them to any session"]) {
    assert.ok(bodies.includes(capability), `benefits should cover "${capability}"`);
  }
});

test("the Today preview explains check-in adjustments and shows what changed", () => {
  const lead = copy.previewLead.toLowerCase();
  for (const capability of ["check in", "changes to match", "what changed and why"]) {
    assert.ok(lead.includes(capability), `preview lead should cover "${capability}"`);
  }
});

test("each benefit stays a short, scannable line", () => {
  for (const index of [1, 2, 3]) {
    const body = copy[`benefit${index}Body` as keyof typeof copy];
    assert.ok(body.length <= 80, `benefit${index}Body should fit about two lines on a phone: ${body}`);
  }
});

test("the closing line repeats the camp promise", () => {
  assert.equal(copy.finalTitle, "Your next camp starts here.");
});

test("every locale carries the same PublicHome keys as English", () => {
  const keys = Object.keys(copy).sort();
  for (const [locale, catalog] of Object.entries(messages)) {
    assert.deepEqual(Object.keys(catalog.PublicHome).sort(), keys, `${locale} PublicHome keys`);
  }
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

test("every locale translates the headline and the two-line split matches it", () => {
  for (const [locale, catalog] of Object.entries(messages)) {
    const home = catalog.PublicHome;
    assert.equal(home.heroTitle, `${home.heroLine1} ${home.heroLine2}`, `${locale} headline split`);
    if (locale !== "en") assert.notEqual(home.heroTitle, copy.heroTitle, `${locale} headline is untranslated`);
  }
});
