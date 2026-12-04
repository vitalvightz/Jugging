"use client";

import { useTranslations } from "next-intl";
import { type CSSProperties, type PointerEvent, type ReactNode, useEffect, useRef, useState } from "react";

import { usePrefersReducedMotion } from "@/lib/reduced-motion";
import { useInView } from "@/lib/use-in-view";

const screens = ["Camp", "Rounds", "Sets", "Sparring", "Injury", "Weight", "Iq"] as const;
const number = (index: number) => String(index + 1).padStart(2, "0");

/** How long each screen stays up while the tour plays by itself. */
export const TOUR_SCREEN_MS = 4500;
// A horizontal drag on the phone longer than this changes screen.
const SWIPE_PX = 40;
// How far the finger travels for the next screen to come fully into view.
const DRAG_FULL_PX = 160;

function usePageVisible() {
  const [visible, setVisible] = useState(true);
  useEffect(() => {
    const update = () => setVisible(document.visibilityState !== "hidden");
    update();
    document.addEventListener("visibilitychange", update);
    return () => document.removeEventListener("visibilitychange", update);
  }, []);
  return visible;
}

/**
 * The landing's product tour: real phone captures in one device frame. It
 * plays by itself while on screen and holds on mouse hover, keyboard focus,
 * a finger on the phone, a hidden tab, or reduced motion. On phones the screen
 * follows a swipe to the next or previous capture; on desktop the feature bar
 * under the hero picks one directly.
 */
export function LandingTour({ children }: { children: ReactNode }) {
  const t = useTranslations("PublicHome");
  const reduceMotion = usePrefersReducedMotion();
  const pageVisible = usePageVisible();
  const [ref, inView] = useInView<HTMLDivElement>({ threshold: 0.3 });
  const [index, setIndex] = useState(1);
  // Bumped on every change, so a manual pick restarts the full time.
  const [round, setRound] = useState(0);
  const [hovered, setHovered] = useState(false);
  const [focused, setFocused] = useState(false);
  const [drag, setDrag] = useState<number | null>(null);
  const swipeFrom = useRef<number | null>(null);
  const count = screens.length;
  const playing = !reduceMotion && !hovered && !focused && drag === null && inView === true && pageVisible;

  const go = (next: number) => {
    setIndex(((next % count) + count) % count);
    setRound((value) => value + 1);
  };

  useEffect(() => {
    if (!playing) return;
    const timer = window.setTimeout(() => {
      setIndex((value) => (value + 1) % count);
      setRound((value) => value + 1);
    }, TOUR_SCREEN_MS);
    return () => window.clearTimeout(timer);
  }, [playing, index, round, count]);

  const onPointerDown = (event: PointerEvent<HTMLDivElement>) => {
    if (event.pointerType === "mouse" && event.button !== 0) return;
    swipeFrom.current = event.clientX;
    event.currentTarget.setPointerCapture?.(event.pointerId);
  };
  const onPointerMove = (event: PointerEvent<HTMLDivElement>) => {
    if (swipeFrom.current === null) return;
    setDrag(event.clientX - swipeFrom.current);
  };
  const onPointerUp = (event: PointerEvent<HTMLDivElement>) => {
    if (swipeFrom.current === null) return;
    const moved = event.clientX - swipeFrom.current;
    swipeFrom.current = null;
    setDrag(null);
    if (Math.abs(moved) >= SWIPE_PX) go(index + (moved < 0 ? 1 : -1));
  };
  const onPointerCancel = () => {
    swipeFrom.current = null;
    setDrag(null);
  };

  const dragging = drag !== null && drag !== 0;
  const peek = dragging ? (((index + (drag < 0 ? 1 : -1)) % count) + count) % count : -1;
  const phoneStyle = dragging
    ? ({
        "--tour-drag": `${drag}px`,
        "--tour-peek": Math.min(1, Math.abs(drag) / DRAG_FULL_PX).toFixed(3),
      } as CSSProperties)
    : undefined;
  const screen = screens[index];
  const description = t(`tour${screen}Detail`);

  return (
    <div
      ref={ref}
      className="landing-tour"
      data-playing={playing}
      style={{ "--tour-screen-ms": `${TOUR_SCREEN_MS}ms` } as CSSProperties}
      onPointerEnter={(event) => event.pointerType === "mouse" && setHovered(true)}
      onPointerLeave={() => setHovered(false)}
      onFocus={(event) => event.target.matches(":focus-visible") && setFocused(true)}
      onBlur={(event) => !event.currentTarget.contains(event.relatedTarget) && setFocused(false)}
    >
      {children}
      <div className="tour-stencil" aria-hidden="true">
        <span>Plan</span><span>Adapt</span><span>Train</span><span>Repeat</span>
      </div>
      <figure className="tour-stage" id="tour-preview">
        <div
          className="tour-phone"
          data-dragging={dragging || undefined}
          style={phoneStyle}
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
          onPointerUp={onPointerUp}
          onPointerCancel={onPointerCancel}
        >
          <div className="tour-phone-screen">
            {screens.map((feature, i) => (
              // eslint-disable-next-line @next/next/no-img-element -- pre-sized WebP captures; stacked so changes cross-fade
              <img
                key={feature}
                src={`/brand/tour/${feature.toLowerCase()}.webp`}
                width={1080}
                height={2035}
                alt={i === index ? `${t(`tour${feature}`)}. ${t(`tour${feature}Detail`)}` : ""}
                aria-hidden={i === index ? undefined : true}
                data-active={i === index}
                data-peek={i === peek || undefined}
                loading={Math.abs(i - index) <= 1 ? "eager" : "lazy"}
                decoding="async"
                draggable={false}
              />
            ))}
          </div>
        </div>
        <figcaption className="tour-caption" aria-live={playing ? "off" : "polite"} aria-atomic="true">
          <span>{number(index)} / {number(count - 1)}</span>
          <span key={index} className="tour-caption-text">{description}</span>
        </figcaption>
        <div className="tour-progress" aria-hidden="true">
          {screens.map((feature, i) => (
            <span key={feature} data-state={i === index ? "active" : i < index ? "done" : "todo"}>
              {i === index ? <span key={round} /> : null}
            </span>
          ))}
        </div>
      </figure>
      <div className="tour-selector" role="group" aria-label={t("previewKicker")}>
        <div className="tour-options">
          {screens.map((feature, i) => (
            <button type="button" key={feature} aria-pressed={index === i} aria-controls="tour-preview" onClick={() => go(i)}>
              <span aria-hidden="true">{number(i)}</span>{t(`tour${feature}`)}
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}
