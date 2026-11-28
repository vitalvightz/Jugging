/**
 * The UNLXCK mark as vector geometry, plus the unlock motion.
 *
 * The paths were traced from `public/brand/unlxck-logo.png` (the master
 * artwork) and fitted edge-by-edge, inside a 120-unit square that keeps the
 * master's framing: the mark fills 86% of the height, centred. The mark is two
 * shapes: the U, which never moves, and the shackle. Unlocked, the shackle is
 * the same shape, rotated about a hinge inside the U's right arm. Its size and
 * stroke weight never change.
 */

export const UNLXCK_MARK_VIEWBOX = "0 0 120 120";

export const UNLXCK_BODY_PATH =
  "M28.75 34.05L48.5 47.08L48.5 88.26L60.39 98.74L72.51 88.03L72.51 58.72L92.81 73.08L92.81 91.24L70.85 111.4L49.19 111.4L28.75 91.43Z";

export const UNLXCK_SHACKLE_PATH =
  "M92.81 8.43L92.81 64.48L75.77 52.62L75.77 30.87L60.55 40.99L60.55 30.94Z";

/** Hinge point in viewBox units: the shackle pivots about it to open. */
export const UNLXCK_SHACKLE_HINGE = { x: 85.06, y: 73.03 } as const;

/** Open angle in degrees, clockwise, as the shackle sits in the unlocked artwork. */
export const UNLXCK_SHACKLE_OPEN_DEG = 11.88;

/**
 * Unlock timeline in ms at the default 1100 ms duration. Other durations scale
 * every step in proportion, so the release always lands at 20%.
 */
export const UNLOCK_TIMELINE = {
  durationMs: 1100,
  releaseMs: 220,
  liftPeakMs: 300,
  swingStartMs: 240,
  swingEndMs: 640,
  seatMs: 760,
  /** How far the shackle pops out of the U on release, in viewBox units. */
  liftUnits: 3.2,
  /** The swing overshoots the open angle by 4% before seating. */
  overshoot: 1.04,
} as const;

/** Haptic pulse on release, in ms. */
export const UNLOCK_HAPTIC_MS = 18;

export type ShacklePose = { angle: number; lift: number };

export const LOCKED_POSE: ShacklePose = { angle: 0, lift: 0 };
export const UNLOCKED_POSE: ShacklePose = { angle: UNLXCK_SHACKLE_OPEN_DEG, lift: 0 };

/** CSS-style cubic-bezier easing, solved with Newton's method. */
export function cubicBezier(x1: number, y1: number, x2: number, y2: number): (x: number) => number {
  const sample = (a: number, b: number, t: number) => 3 * a * t * (1 - t) ** 2 + 3 * b * t * t * (1 - t) + t ** 3;
  return (x) => {
    if (x <= 0) return 0;
    if (x >= 1) return 1;
    let t = x;
    for (let i = 0; i < 8; i += 1) {
      const error = sample(x1, x2, t) - x;
      const slope = 3 * x1 * (1 - t) ** 2 + 6 * (x2 - x1) * t * (1 - t) + 3 * (1 - x2) * t * t;
      if (Math.abs(error) < 1e-6 || slope === 0) break;
      t = Math.min(1, Math.max(0, t - error / slope));
    }
    return sample(y1, y2, t);
  };
}

const easeOutQuart = (u: number) => 1 - (1 - u) ** 4;
const swingEase = cubicBezier(0.55, 0, 0.2, 1);
const seatEase = cubicBezier(0.45, 0, 0.55, 1);
const liftFallEase = cubicBezier(0.4, 0, 0.6, 1);
const progress = (ms: number, from: number, to: number) => Math.min(1, Math.max(0, (ms - from) / (to - from)));

/**
 * Where the shackle is `elapsed` ms into an unlock lasting `durationMs`: still
 * until the release, a quick lift out of the U, a rigid swing about the hinge
 * that runs 4% past open, then a short settle into the open angle.
 */
export function unlockPose(elapsed: number, durationMs: number = UNLOCK_TIMELINE.durationMs): ShacklePose {
  const t = UNLOCK_TIMELINE;
  const ms = elapsed * (t.durationMs / durationMs);
  if (ms < t.releaseMs) return LOCKED_POSE;
  if (ms >= t.seatMs) return UNLOCKED_POSE;

  const lift = ms < t.liftPeakMs
    ? t.liftUnits * easeOutQuart(progress(ms, t.releaseMs, t.liftPeakMs))
    : t.liftUnits * (1 - liftFallEase(progress(ms, t.liftPeakMs, t.swingEndMs)));

  const open = UNLXCK_SHACKLE_OPEN_DEG;
  const angle = ms < t.swingEndMs
    ? open * t.overshoot * swingEase(progress(ms, t.swingStartMs, t.swingEndMs))
    : open * (t.overshoot - (t.overshoot - 1) * seatEase(progress(ms, t.swingEndMs, t.seatMs)));

  return { angle, lift };
}

/** SVG transform for the shackle path: lift along its own axis, then rotate about the hinge. */
export function shackleTransform({ angle, lift }: ShacklePose): string | undefined {
  if (angle === 0 && lift === 0) return undefined;
  const { x, y } = UNLXCK_SHACKLE_HINGE;
  const rotate = `rotate(${round(angle)} ${x} ${y})`;
  return lift === 0 ? rotate : `${rotate} translate(0 ${round(-lift)})`;
}

const round = (value: number) => Math.round(value * 1000) / 1000;
