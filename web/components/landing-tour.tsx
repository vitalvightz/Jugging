"use client";

import Image from "next/image";
import { useTranslations } from "next-intl";
import { type ReactNode, useRef, useState } from "react";

const screens = ["Camp", "Rounds", "Sets", "Sparring", "Injury", "Weight", "Iq"] as const;
const number = (index: number) => String(index + 1).padStart(2, "0");

export function LandingTour({ children }: { children: ReactNode }) {
  const t = useTranslations("PublicHome");
  const [index, setIndex] = useState(1);
  const [expanded, setExpanded] = useState(false);
  const trigger = useRef<HTMLButtonElement>(null);
  const screen = screens[index];
  const description = t(`tour${screen}Detail`);

  return (
    <div className="landing-tour">
      {children}
      <div className="tour-stencil" aria-hidden="true">
        <span>Plan</span><span>Adapt</span><span>Train</span><span>Repeat</span>
      </div>
      <figure className="tour-stage" id="tour-preview">
        <div className="tour-phone">
          <div className="tour-phone-screen">
            <Image key={screen} src={`/brand/tour/${screen.toLowerCase()}.webp`}
              width={589} height={1110} alt={`${t(`tour${screen}`)}. ${description}`}
              unoptimized loading="eager" />
          </div>
        </div>
        <figcaption className="tour-caption" aria-live="polite" aria-atomic="true">
          <span>{number(index)} / {number(screens.length - 1)}</span>
          {description}
        </figcaption>
      </figure>
      <div className="tour-selector" role="group" aria-label={t("previewKicker")}
        onBlur={event => {
          if (!event.currentTarget.contains(event.relatedTarget)) setExpanded(false);
        }}
        onKeyDown={event => {
          if (event.key === "Escape" && expanded) {
            setExpanded(false);
            trigger.current?.focus();
          }
        }}>
        <button type="button" className="tour-picker" ref={trigger} aria-expanded={expanded}
          aria-controls="tour-options" onClick={() => setExpanded(!expanded)}>
          <span className="tour-label">{t("previewKicker")}</span>
          <strong><small>{number(index)}</small> {t(`tour${screen}`)}</strong>
          <span className="tour-chevron" aria-hidden="true" />
        </button>
        <div id="tour-options" className="tour-options" data-open={expanded}>
          {screens.map((feature, i) => (
            <button type="button" key={feature} aria-pressed={index === i}
              aria-controls="tour-preview" onClick={() => {
                setIndex(i);
                setExpanded(false);
                if (trigger.current?.offsetWidth) trigger.current.focus();
              }}>
              <span aria-hidden="true">{number(i)}</span>{t(`tour${feature}`)}
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}
