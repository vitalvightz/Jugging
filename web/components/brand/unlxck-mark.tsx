"use client";

import { useLayoutEffect, useRef, type SVGProps } from "react";
import {
  LOCKED_POSE,
  UNLOCK_HAPTIC_MS,
  UNLOCK_TIMELINE,
  UNLOCKED_POSE,
  UNLXCK_BODY_PATH,
  UNLXCK_MARK_VIEWBOX,
  UNLXCK_SHACKLE_PATH,
  shackleTransform,
  unlockPose,
} from "@/lib/brand/unlxck-mark";

type UnlxckMarkProps = Omit<SVGProps<SVGSVGElement>, "children" | "viewBox" | "width" | "height"> & {
  /** Rendered width and height (px number or CSS length). Defaults to 1em, so it follows font size. */
  size?: number | string;
  /** Length of the unlock in ms; every step scales with it. */
  duration?: number;
  /** Extra time in the locked pose before starting the unlock, in ms. */
  delayMs?: number;
  /** Draw the shackle open. */
  unlocked?: boolean;
  /** When `unlocked` turns on, play the unlock instead of jumping to it. */
  animate?: boolean;
  /** Vibrate once on release (supported devices only). */
  haptics?: boolean;
  /** Fires when the shackle releases, 20% into the unlock after any delay. */
  onRelease?: () => void;
  /** Accessible name. Without one the mark is decorative and hidden from assistive tech. */
  title?: string;
};

const prefersReducedMotion = () =>
  typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches === true;

/**
 * The UNLXCK mark as inline SVG. It takes `currentColor`, so it follows the
 * theme like text does. Unlocking moves only the shackle; the U stays fixed.
 * With reduced motion the mark goes straight to the open pose with no haptics.
 */
export function UnlxckMark({
  unlocked = false, animate = false, haptics = false, size = "1em",
  duration = UNLOCK_TIMELINE.durationMs, delayMs = 0, onRelease, title, ...svg
}: UnlxckMarkProps) {
  const shackle = useRef<SVGPathElement>(null);
  const callbacks = useRef({ onRelease, haptics });
  useLayoutEffect(() => { callbacks.current = { onRelease, haptics }; });
  const playing = unlocked && animate;

  useLayoutEffect(() => {
    const path = shackle.current;
    if (!path || !playing) return;
    const setPose = (pose: typeof LOCKED_POSE) => {
      const transform = shackleTransform(pose);
      if (transform) path.setAttribute("transform", transform);
      else path.removeAttribute("transform");
    };
    if (prefersReducedMotion()) {
      setPose(UNLOCKED_POSE);
      return;
    }
    const scale = duration / UNLOCK_TIMELINE.durationMs;
    const releaseAt = UNLOCK_TIMELINE.releaseMs * scale;
    const seatAt = UNLOCK_TIMELINE.seatMs * scale; // the shackle is at rest from here on
    let released = false;
    let start: number | null = null;
    let frame = 0;
    const tick = (now: number) => {
      start ??= now + delayMs;
      const elapsed = now - start;
      setPose(unlockPose(elapsed, duration));
      if (!released && elapsed >= releaseAt) {
        released = true;
        if (callbacks.current.haptics) navigator.vibrate?.(UNLOCK_HAPTIC_MS);
        callbacks.current.onRelease?.();
      }
      if (elapsed < seatAt) frame = requestAnimationFrame(tick);
    };
    setPose(LOCKED_POSE);
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [playing, duration, delayMs]);

  const staticTransform = shackleTransform(unlocked && !animate ? UNLOCKED_POSE : LOCKED_POSE);
  return (
    <svg viewBox={UNLXCK_MARK_VIEWBOX} width={size} height={size} fill="currentColor" role={title ? "img" : undefined}
      aria-hidden={title ? undefined : true} data-state={unlocked ? "unlocked" : "locked"} {...svg}>
      {title ? <title>{title}</title> : null}
      <path d={UNLXCK_BODY_PATH} />
      <path ref={shackle} d={UNLXCK_SHACKLE_PATH} transform={staticTransform} />
    </svg>
  );
}
