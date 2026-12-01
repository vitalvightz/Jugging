import assert from "node:assert/strict";
import test from "node:test";

import { heartbeatBpm } from "./fight-iq-sound.ts";

test("the heartbeat starts calm, quickens with time and caps out", () => {
  assert.equal(heartbeatBpm(0), 68);
  assert.equal(heartbeatBpm(10_000), 88);
  assert.equal(heartbeatBpm(60_000), 112);
  assert.equal(heartbeatBpm(-5), 68);
});
