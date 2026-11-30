import test from "node:test";
import assert from "node:assert/strict";
import { injuryImpactRiseText, readInjuryImpact, writeInjuryImpact } from "./injury-impact.ts";

test("impact round-trips without dropping safety flags or athlete notes", () => {
  const original = "Worse when punching [red_flags:none]";
  const tagged = writeInjuryImpact(original, "cant_train");
  assert.equal(readInjuryImpact(tagged)?.label, "Can’t train normally");
  const updated = writeInjuryImpact(tagged, "limiting");
  assert.equal(readInjuryImpact(updated)?.flagSeverity, "moderate");
  assert.equal(writeInjuryImpact(updated, ""), original);
  assert.equal(updated.match(/training_impact/g)?.length, 1);
});

test("legacy severity is never presented as an athlete's functional answer", () => {
  assert.equal(readInjuryImpact("moderate shoulder strain"), undefined);
  assert.equal(readInjuryImpact("[training_impact:unknown]"), undefined);
});

test("a recent impact rise names when and both levels", () => {
  assert.equal(injuryImpactRiseText({ from_impact: "not_limiting", to_impact: "limiting", changed_at: "2026-11-28T09:00:00+00:00" }),
    "Impact up since Sat 28 Nov: Not limiting me → Limiting me");
  assert.equal(injuryImpactRiseText({ from_impact: "limiting", to_impact: "cant_train", changed_at: "not a date" }),
    "Impact up: Limiting me → Can’t train normally");
});
