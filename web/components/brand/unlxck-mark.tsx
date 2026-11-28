"use client";

import { useLayoutEffect, useRef, type SVGProps } from "react";
import {
  LOCKED_POSE,
  UNLOCK_HAPTICS,
  UNLOCK_TIMELINE,
  UNLOCKED_POSE,
  UNLXCK_BODY_PATH,
  UNLXCK_MARK_VIEWBOX,
  UNLXCK_SHACKLE_PATH,
  shackleTransform,
  unlockPose,
} from "@/lib/brand/unlxck-mark";

type UnlxckMarkProps = Omit<SVGProps<SVGSVGElement>, "children" | "viewBox"> & {
  /** Draw the shackle open. */
  unlocked?: boolean;
  /** When `unlocked` turns on, play the unlock instead of jumping to it. */
  animate?: boolean;
  /** Vibrate on release and when the shackle hits its stop (supported devices only). */
  haptics?: boolean;
  /** Fires when the shackle releases, 220 ms into the unlock. */
  onRelease?: () => void;
  /** Fires when the shackle reaches its stop, 640 ms into the unlock. */
  onSeat?: () => void;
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
export function UnlxckMark({ unlocked = false, animate = false, haptics = false, onRelease, onSeat, title, ...svg }: UnlxckMarkProps) {
  const shackle = useRef<SVGPathElement>(null);
  const callbacks = useRef({ onRelease, onSeat, haptics });
  useLayoutEffect(() => { callbacks.current = { onRelease, onSeat, haptics }; });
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
    const cues = [
      { at: UNLOCK_TIMELINE.releaseMs, pulse: UNLOCK_HAPTICS.releaseMs, fire: () => callbacks.current.onRelease?.() },
      { at: UNLOCK_TIMELINE.swingEndMs, pulse: UNLOCK_HAPTICS.seatMs, fire: () => callbacks.current.onSeat?.() },
    ];
    let next = 0;
    let start: number | null = null;
    let frame = 0;
    const tick = (now: number) => {
      start ??= now;
      const elapsed = now - start;
      setPose(unlockPose(elapsed));
      while (next < cues.length && elapsed >= cues[next].at) {
        const cue = cues[next++];
        if (callbacks.current.haptics) navigator.vibrate?.(cue.pulse);
        cue.fire();
      }
      if (elapsed < UNLOCK_TIMELINE.durationMs) frame = requestAnimationFrame(tick);
    };
    setPose(LOCKED_POSE);
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [playing]);

  const staticTransform = shackleTransform(unlocked && !animate ? UNLOCKED_POSE : LOCKED_POSE);
  return (
    <svg viewBox={UNLXCK_MARK_VIEWBOX} fill="currentColor" role={title ? "img" : undefined}
      aria-hidden={title ? undefined : true} data-state={unlocked ? "unlocked" : "locked"} {...svg}>
      {title ? <title>{title}</title> : null}
      <path d={UNLXCK_BODY_PATH} />
      <path ref={shackle} d={UNLXCK_SHACKLE_PATH} transform={staticTransform} />
    </svg>
  );
}
