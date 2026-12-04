"use client";

import { useTranslations } from "next-intl";
import { type CSSProperties, type PointerEvent, type ReactNode, useEffect, useLayoutEffect, useRef, useState } from "react";

import { usePrefersReducedMotion } from "@/lib/reduced-motion";
import { useInView } from "@/lib/use-in-view";

const screens = ["Camp", "Rounds", "Sets", "Sparring", "Injury", "Weight", "Iq"] as const;
const number = (index: number) => String(index + 1).padStart(2, "0");

/** How long each screen stays up while the tour plays by itself. */
export const TOUR_SCREEN_MS = 4500;
// A horizontal drag on the phone longer than this changes screen.
const SWIPE_PX = 40;
// How long a slide takes; the screen that left is parked off to the side after.
const SLIDE_MS = 600;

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
 * a finger on the phone, a hidden tab, or reduced motion. Captures sit side by
 * side and slide like a native carousel: the screens move with a finger and
 * carry on to the next or previous one on release; on desktop the feature bar
 * under the hero picks one directly and slides it in from that side.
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
  // The screen that just slid out, and which way the tour moved, so a pick from
  // the feature bar slides the old screen out on the side it should.
  // `jump` marks a pick from far away: the screens in between change sides,
  // and they do it instantly so none of them slides across the phone.
  const [leaving, setLeaving] = useState<{ from: number; dir: 1 | -1; jump?: boolean } | null>(null);
  // A pick more than one screen away first parks that screen right beside the
  // current one, so it slides in next to it instead of across the row.
  const [staged, setStaged] = useState<{ target: number; dir: 1 | -1 } | null>(null);
  const phoneRef = useRef<HTMLDivElement>(null);
  const swipeFrom = useRef<number | null>(null);
  const count = screens.length;
  const playing = !reduceMotion && !hovered && !focused && drag === null && inView === true && pageVisible;

  const slideTo = (target: number, dir: 1 | -1, jump = false) => {
    setLeaving({ from: index, dir, jump });
    setIndex(target);
    setRound((value) => value + 1);
  };

  const go = (next: number, dir?: 1 | -1) => {
    const target = ((next % count) + count) % count;
    if (target === index) {
      setRound((value) => value + 1);
      return;
    }
    const ahead = (target - index + count) % count;
    const way = dir ?? (ahead <= count / 2 ? 1 : -1);
    if (ahead === 1 || ahead === count - 1) slideTo(target, way);
    else setStaged({ target, dir: way });
  };

  // The parked screen has been laid out beside the current one (reading the
  // layout makes the browser place it there first); now slide it in.
  useLayoutEffect(() => {
    if (!staged) return;
    void phoneRef.current?.offsetWidth;
    slideTo(staged.target, staged.dir, true);
    setStaged(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- runs once per parked pick
  }, [staged]);

  useEffect(() => {
    if (!leaving) return;
    const timer = window.setTimeout(() => setLeaving(null), SLIDE_MS);
    return () => window.clearTimeout(timer);
  }, [leaving]);

  useEffect(() => {
    if (!playing) return;
    const timer = window.setTimeout(() => {
      setLeaving({ from: index, dir: 1 });
      setIndex((index + 1) % count);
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
    if (Math.abs(moved) >= SWIPE_PX) go(index + (moved < 0 ? 1 : -1), moved < 0 ? 1 : -1);
  };
  const onPointerCancel = () => {
    swipeFrom.current = null;
    setDrag(null);
  };

  const dragging = drag !== null && drag !== 0;
  const phoneStyle = dragging ? ({ "--tour-drag": `${drag}px` } as CSSProperties) : undefined;
  // Each capture's place in the row, in screen widths from the one showing:
  // -1 left, 0 on screen, 1 right. The row wraps, so the last screen sits left
  // of the first. The one that just left keeps the side it went out on.
  const place = (i: number) => {
    if (staged && i === staged.target) return staged.dir;
    if (leaving && i === leaving.from && i !== index) return -leaving.dir;
    const ahead = (i - index + count) % count;
    return ahead > count / 2 ? ahead - count : ahead;
  };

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
          ref={phoneRef}
          className="tour-phone"
          data-dragging={dragging || undefined}
          style={phoneStyle}
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
          onPointerUp={onPointerUp}
          onPointerCancel={onPointerCancel}
        >
          <div className="tour-phone-screen">
            {screens.map((feature, i) => {
              const at = place(i);
              return (
                // eslint-disable-next-line @next/next/no-img-element -- pre-sized WebP captures, laid side by side to slide
                <img
                  key={feature}
                  src={`/brand/tour/${feature.toLowerCase()}.webp`}
                  width={1080}
                  height={2035}
                  alt={i === index ? `${t(`tour${feature}`)}. ${t(`tour${feature}Detail`)}` : ""}
                  aria-hidden={i === index ? undefined : true}
                  data-active={i === index}
                  data-far={Math.abs(at) > 1 || undefined}
                  data-snap={staged?.target === i || (leaving?.jump && i !== index && i !== leaving.from) || undefined}
                  style={{ "--tour-at": at } as CSSProperties}
                  loading={Math.abs(at) <= 1 ? "eager" : "lazy"}
                  decoding="async"
                  draggable={false}
                />
              );
            })}
          </div>
        </div>
        {/* Phones and tablets: a panel under the phone names the screen, steps
            either way with arrows, and shows all seven parts of the tour. A
            swipe on the phone still works. Desktop keeps the feature bar. */}
        <figcaption className="tour-caption">
          <div className="tour-nav">
            <button type="button" className="tour-step" aria-label={t("tourPrev")} aria-controls="tour-preview" onClick={() => go(index - 1, -1)}>
              <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true"><path d="M14.5 6 8.5 12l6 6" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" /></svg>
            </button>
            <p className="tour-nav-title" aria-hidden="true">
              <span>{number(index)} / {number(count - 1)}</span>
              {t(`tour${screens[index]}`)}
            </p>
            <button type="button" className="tour-step" aria-label={t("tourNext")} aria-controls="tour-preview" onClick={() => go(index + 1, 1)}>
              <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true"><path d="m9.5 6 6 6-6 6" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" /></svg>
            </button>
          </div>
          <div className="tour-progress" aria-hidden="true">
            {screens.map((feature, i) => (
              <span key={feature} data-state={i === index ? "active" : i < index ? "done" : "todo"}>
                {i === index ? <span key={round} /> : null}
              </span>
            ))}
          </div>
          <p className="tour-caption-line" aria-live={playing ? "off" : "polite"} aria-atomic="true">
            <span className="tour-caption-count">{number(index)} / {number(count - 1)}</span>
            {/* Every line is laid in the same cell, so the caption is always as
                tall as the longest one and the page never shifts between screens. */}
            <span className="tour-caption-texts">
              {screens.map((feature, i) => (
                <span key={feature} className="tour-caption-text" data-active={i === index} aria-hidden={i === index ? undefined : true}>
                  {t(`tour${feature}Detail`)}
                </span>
              ))}
            </span>
          </p>
        </figcaption>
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
