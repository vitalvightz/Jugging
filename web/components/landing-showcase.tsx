"use client";

import { useTranslations } from "next-intl";
import { type CSSProperties, type KeyboardEvent, type PointerEvent, useEffect, useId, useRef, useState } from "react";

import { usePrefersReducedMotion } from "@/lib/reduced-motion";
import { useInView } from "@/lib/use-in-view";

export type ShowcaseSlideId =
  | "today"
  | "plan"
  | "timer"
  | "sets"
  | "log"
  | "rehab"
  | "weight"
  | "fightIq"
  | "coach"
  | "import";

/** One phone screenshot, stored as /public/showcase/<id>.webp at 780 × 1688. */
export type ShowcaseSlide = { id: ShowcaseSlideId; src: string };

// Screens shown on the landing, in order. The section renders nothing when
// this is empty. Coach screens ("coach") and plan import ("import") have copy
// ready and are added once their screenshots exist.
export const SHOWCASE_SLIDES: readonly ShowcaseSlide[] = (
  ["plan", "timer", "sets", "log", "rehab", "weight", "fightIq"] as const
).map((id) => ({ id, src: `/showcase/${id}.webp` }));

/** How long each screen stays up while the slideshow plays. */
export const SHOWCASE_SLIDE_MS = 5000;
// A horizontal drag longer than this on the phone changes screen.
const SWIPE_PX = 40;
// How far the finger travels for the next screen to come fully into view.
const DRAG_FULL_PX = 180;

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
 * The landing's app slideshow: real screens in a phone frame, one at a time.
 * It plays on its own while on screen, and holds on hover, on keyboard focus
 * or in a hidden tab. Arrows, the tabs and swipes move back and forth by hand,
 * and each move gives the new screen its full time. Under reduced motion it
 * never advances by itself. The screen titles are a tab list, so every screen can
 * be picked directly; on phones the tabs show as progress segments and the
 * caption sits under the phone.
 */
export function LandingShowcase({ slides = SHOWCASE_SLIDES }: Readonly<{ slides?: readonly ShowcaseSlide[] }>) {
  const t = useTranslations("Showcase");
  const id = useId();
  const reduceMotion = usePrefersReducedMotion();
  const pageVisible = usePageVisible();
  const [ref, inView] = useInView<HTMLElement>({ threshold: 0.35 });
  const [active, setActive] = useState(0);
  // Bumped on every change of screen, so the progress bar restarts even when
  // the same screen is picked again.
  const [round, setRound] = useState(0);
  const [hovered, setHovered] = useState(false);
  const [focused, setFocused] = useState(false);
  const remaining = useRef(SHOWCASE_SLIDE_MS);
  const tabs = useRef<(HTMLButtonElement | null)[]>([]);
  const swipeFrom = useRef<number | null>(null);
  // How far the screen is being dragged right now, in px; null when not.
  const [drag, setDrag] = useState<number | null>(null);

  const count = slides.length;
  const playing =
    count > 1 && !reduceMotion && !hovered && !focused && drag === null && inView === true && pageVisible;

  const go = (index: number) => {
    setActive(((index % count) + count) % count);
    setRound((value) => value + 1);
  };

  // A new screen always gets its full time; a pause keeps what was left.
  useEffect(() => {
    remaining.current = SHOWCASE_SLIDE_MS;
  }, [active, round]);

  useEffect(() => {
    if (!playing) return;
    const started = Date.now();
    const timer = window.setTimeout(() => {
      setActive((value) => (value + 1) % count);
      setRound((value) => value + 1);
    }, remaining.current);
    return () => {
      window.clearTimeout(timer);
      remaining.current = Math.max(0, remaining.current - (Date.now() - started));
    };
  }, [playing, active, round, count]);

  if (count === 0) return null;

  const title = (slide: ShowcaseSlide) => t(`slides.${slide.id}.title`);
  const body = (slide: ShowcaseSlide) => t(`slides.${slide.id}.body`);
  const tabId = (index: number) => `${id}-tab-${index}`;
  const panelId = `${id}-panel`;
  const headingId = `${id}-heading`;
  const current = slides[active];

  const pick = (index: number) => {
    const next = ((index % count) + count) % count;
    go(next);
    tabs.current[next]?.focus();
  };

  const onTabKey = (event: KeyboardEvent<HTMLButtonElement>) => {
    const moves: Record<string, number> = {
      ArrowRight: active + 1,
      ArrowDown: active + 1,
      ArrowLeft: active - 1,
      ArrowUp: active - 1,
      Home: 0,
      End: count - 1,
    };
    if (!(event.key in moves)) return;
    event.preventDefault();
    pick(moves[event.key]);
  };

  // The screen follows the finger, and the next (or previous) screen comes
  // into focus underneath; letting go past SWIPE_PX changes screen.
  const onPointerDown = (event: PointerEvent<HTMLDivElement>) => {
    if (count < 2 || (event.pointerType === "mouse" && event.button !== 0)) return;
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
    if (Math.abs(moved) >= SWIPE_PX) go(active + (moved < 0 ? 1 : -1));
  };
  const onPointerCancel = () => {
    swipeFrom.current = null;
    setDrag(null);
  };

  const dragging = drag !== null && drag !== 0;
  const peekIndex = dragging ? (((active + (drag < 0 ? 1 : -1)) % count) + count) % count : -1;
  const phoneStyle = dragging
    ? ({
        "--showcase-drag": `${drag}px`,
        "--showcase-peek": Math.min(1, Math.abs(drag) / DRAG_FULL_PX).toFixed(3),
      } as CSSProperties)
    : undefined;

  return (
    <section
      ref={ref}
      className="public-showcase"
      aria-labelledby={headingId}
      data-playing={playing}
      data-reduced-motion={reduceMotion || undefined}
      style={{ "--showcase-slide-ms": `${SHOWCASE_SLIDE_MS}ms` } as CSSProperties}
      onPointerEnter={(event) => event.pointerType === "mouse" && setHovered(true)}
      onPointerLeave={() => setHovered(false)}
      onFocus={(event) => event.target.matches(":focus-visible") && setFocused(true)}
      onBlur={(event) => !event.currentTarget.contains(event.relatedTarget) && setFocused(false)}
    >
      <div className="public-showcase-copy">
        <div className="public-section-head">
          <p className="kicker">{t("kicker")}</p>
          <h2 id={headingId}>{t("title")}</h2>
        </div>

        <div className="public-showcase-controls">
          <div className="public-showcase-tabs" role="tablist" aria-label={t("label")}>
            {slides.map((slide, index) => {
              const selected = index === active;
              return (
                <button
                  key={slide.id}
                  ref={(node) => {
                    tabs.current[index] = node;
                  }}
                  type="button"
                  role="tab"
                  id={tabId(index)}
                  className="public-showcase-tab"
                  aria-selected={selected}
                  aria-controls={panelId}
                  tabIndex={selected ? 0 : -1}
                  onClick={() => go(index)}
                  onKeyDown={onTabKey}
                >
                  <span className="public-showcase-bar" aria-hidden="true">
                    <span
                      key={selected ? round : "idle"}
                      className="public-showcase-fill"
                      data-state={selected ? "active" : index < active ? "done" : "todo"}
                    />
                  </span>
                  <span className="public-showcase-tab-text">
                    <span className="public-showcase-tab-title">{title(slide)}</span>
                    <span className="public-showcase-tab-body" aria-hidden={!selected}>
                      <span>{body(slide)}</span>
                    </span>
                  </span>
                </button>
              );
            })}
          </div>
          {count > 1 ? (
            <div className="public-showcase-arrows">
              <button type="button" className="public-showcase-arrow" aria-label={t("previous")} onClick={() => go(active - 1)}>
                <svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true">
                  <path d="M10 3.5 5.5 8l4.5 4.5" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
                </svg>
              </button>
              <button type="button" className="public-showcase-arrow" aria-label={t("next")} onClick={() => go(active + 1)}>
                <svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true">
                  <path d="M6 3.5 10.5 8 6 12.5" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
                </svg>
              </button>
            </div>
          ) : null}
        </div>
      </div>

      <div
        className="public-showcase-stage"
        id={panelId}
        role="tabpanel"
        aria-labelledby={tabId(active)}
        aria-live={playing ? "off" : "polite"}
      >
        <div
          className="public-showcase-phone"
          data-dragging={dragging || undefined}
          style={phoneStyle}
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
          onPointerUp={onPointerUp}
          onPointerCancel={onPointerCancel}
        >
          {slides.map((slide, index) => (
            // eslint-disable-next-line @next/next/no-img-element -- pre-sized WebP screenshots; no resizing needed
            <img
              key={slide.id}
              src={slide.src}
              alt={index === active ? t("alt", { title: title(slide) }) : ""}
              aria-hidden={index === active ? undefined : true}
              data-active={index === active}
              data-peek={index === peekIndex || undefined}
              width={780}
              height={1688}
              loading={index < 2 ? "eager" : "lazy"}
              decoding="async"
              draggable={false}
            />
          ))}
          {/* A light passing over the glass on each change; remounted per
              change so it replays. Decorative only. */}
          {round > 0 ? <span key={round} className="public-showcase-sheen" aria-hidden="true" /> : null}
        </div>
        <p key={current.id} className="public-showcase-caption" aria-hidden="true">
          <span className="public-showcase-caption-title">{title(current)}</span>
          <span className="public-showcase-caption-body">{body(current)}</span>
        </p>
      </div>
    </section>
  );
}
