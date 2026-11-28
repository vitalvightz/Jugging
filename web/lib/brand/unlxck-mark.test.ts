import assert from "node:assert/strict";
import test from "node:test";

import {
  UNLOCK_TIMELINE,
  UNLXCK_SHACKLE_HINGE,
  UNLXCK_SHACKLE_OPEN_DEG,
  shackleTransform,
  unlockPose,
} from "./unlxck-mark";

test("the shackle holds still until the release, which lands on the blur's 20% frame", () => {
  assert.equal(UNLOCK_TIMELINE.releaseMs / UNLOCK_TIMELINE.durationMs, 0.2);
  for (const ms of [-50, 0, 100, UNLOCK_TIMELINE.releaseMs - 1]) {
    assert.deepEqual(unlockPose(ms), { angle: 0, lift: 0 }, `${ms} ms`);
  }
});

test("the unlock ends exactly on the open pose and stays there", () => {
  for (const ms of [UNLOCK_TIMELINE.seatMs, UNLOCK_TIMELINE.durationMs, 5000]) {
    assert.deepEqual(unlockPose(ms), { angle: UNLXCK_SHACKLE_OPEN_DEG, lift: 0 });
  }
});

test("the swing overshoots into the stop, then seats without going backwards past open", () => {
  const peak = unlockPose(UNLOCK_TIMELINE.swingEndMs).angle;
  assert.ok(Math.abs(peak - UNLXCK_SHACKLE_OPEN_DEG * UNLOCK_TIMELINE.overshoot) < 1e-6);
  let previous = 0;
  for (let ms = UNLOCK_TIMELINE.releaseMs; ms <= UNLOCK_TIMELINE.swingEndMs; ms += 1) {
    const { angle } = unlockPose(ms);
    assert.ok(angle >= previous - 1e-9, `swing reversed at ${ms} ms`);
    previous = angle;
  }
  for (let ms = UNLOCK_TIMELINE.swingEndMs; ms <= UNLOCK_TIMELINE.seatMs; ms += 1) {
    assert.ok(unlockPose(ms).angle >= UNLXCK_SHACKLE_OPEN_DEG - 1e-9, `seat undershot at ${ms} ms`);
  }
});

test("the motion is continuous: even the release pop moves under 0.2 units per ms", () => {
  let previous = unlockPose(0);
  for (let ms = 1; ms <= UNLOCK_TIMELINE.durationMs; ms += 1) {
    const pose = unlockPose(ms);
    assert.ok(Math.abs(pose.angle - previous.angle) < 0.2, `angle jump at ${ms} ms`);
    assert.ok(Math.abs(pose.lift - previous.lift) < 0.2, `lift jump at ${ms} ms`);
    previous = pose;
  }
});

test("other durations scale the whole timeline", () => {
  assert.deepEqual(unlockPose(110, 550), unlockPose(220));
  assert.deepEqual(unlockPose(300, 2200), unlockPose(150));
  assert.equal(unlockPose(550, 550).angle, UNLXCK_SHACKLE_OPEN_DEG);
});

test("the lift pops out on release and is fully back by the stop", () => {
  assert.ok(Math.abs(unlockPose(UNLOCK_TIMELINE.liftPeakMs).lift - UNLOCK_TIMELINE.liftUnits) < 1e-6);
  assert.equal(unlockPose(UNLOCK_TIMELINE.swingEndMs).lift, 0);
});

test("transforms rotate about the hinge and leave the locked shackle untouched", () => {
  assert.equal(shackleTransform({ angle: 0, lift: 0 }), undefined);
  const { x, y } = UNLXCK_SHACKLE_HINGE;
  assert.equal(shackleTransform({ angle: UNLXCK_SHACKLE_OPEN_DEG, lift: 0 }), `rotate(11.88 ${x} ${y})`);
  assert.equal(shackleTransform({ angle: 5, lift: 2 }), `rotate(5 ${x} ${y}) translate(0 -2)`);
});
