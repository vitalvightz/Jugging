"use client";

import Link from "next/link";
import type { CSSProperties, ReactNode } from "react";
import { useTranslations } from "next-intl";

import { CoachAttentionCard } from "@/components/coach-attention-card";
import { LandingFeaturePanel } from "@/components/landing-feature-panel";
import { LandingTour } from "@/components/landing-tour";
import { useRememberLanding } from "@/lib/landing-choice";
import { PRIVACY_HREF, SUPPORT_EMAIL, TERMS_HREF } from "@/lib/legal-documents";

// The coach tour: real captures of the coach workspace with demo fighters, in
// /brand/coach-tour, captioned with what the coach gets rather than the feature.
const COACH_SCREENS = ["Alerts", "Import", "Build", "Workload", "Weight", "Chat", "Feedback"] as const;
const COACH_STENCIL = ["Watch", "Guide", "Push", "Repeat"] as const;
const SIGNUP_HREF = "/signup?role=coach";

const riseDelay = (ms: number) => ({ "--rise-delay": `${ms}ms` }) as CSSProperties;

// Line icons for the four coach outcomes: a clock (time back), a person
// joining two others (more fighters), a small chart (better decisions), a
// star badge (a higher standard). Decorative; the headings carry the meaning.
const COACH_BENEFIT_ICONS: ReactNode[] = [
  <svg key="time" viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
    <circle className="icon-draw" pathLength={1} cx="12" cy="12" r="8.5" />
    <path className="icon-fade" d="M12 7.5V12l3 2" />
  </svg>,
  <svg key="capacity" viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
    <circle className="icon-draw" pathLength={1} cx="9" cy="8" r="3.5" />
    <path className="icon-draw" pathLength={1} d="M2.5 20c0-3.6 2.9-6 6.5-6s6.5 2.4 6.5 6" />
    <path className="icon-fade" d="M19 8v6M16 11h6" />
  </svg>,
  <svg key="decisions" viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
    <rect className="icon-draw" pathLength={1} x="3.5" y="3.5" width="17" height="17" rx="2.5" />
    <path className="icon-fade" d="m7 15 3.5-4 3 2.5L17 9" />
  </svg>,
  <svg key="standard" viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
    <path className="icon-draw" pathLength={1} d="M12 2.5 19.5 5v6.5c0 4.5-3.2 8-7.5 10-4.3-2-7.5-5.5-7.5-10V5L12 2.5Z" />
    <path className="icon-fade" d="m12 7.5 1.3 2.7 3 .4-2.2 2.1.5 3-2.6-1.4-2.6 1.4.5-3-2.2-2.1 3-.4L12 7.5Z" />
  </svg>,
];

function Arrow() {
  return (
    <svg className="public-cta-arrow" viewBox="0 0 20 20" width="18" height="18" aria-hidden="true">
      <path d="M4 10h11m-4.5-4.5L15 10l-4.5 4.5" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

/**
 * The public page for coaches. It sells what a coach gets (control,
 * confidence, time, capacity, professional standing) and uses the
 * workspace's real screens as the evidence. Same parts as the fighter home
 * page: hero over a phone tour, one illustrated section, the outcomes, and a
 * closing call to action. It never promises team accounts, which are not
 * available yet. Shown at unlxck.com to signed-out visitors and at /coaches.
 *
 * `remember` is false on unlxck.com itself, which only shows the stored choice.
 */
export function CoachLanding({ remember = true }: Readonly<{ remember?: boolean }> = {}) {
  useRememberLanding("coach", remember);
  const t = useTranslations("CoachHome");
  const home = useTranslations("PublicHome");
  const benefits = [1, 2, 3, 4].map((index) => ({
    title: t(`benefit${index}Title`),
    body: t(`benefit${index}Body`),
    icon: COACH_BENEFIT_ICONS[index - 1],
  }));
  const start = (
    <Link href={SIGNUP_HREF} className="cta public-hero-cta">
      <span>{t("start")}</span>
      <Arrow />
    </Link>
  );

  return (
    <div className="public-landing public-landing--coaches">
      <LandingTour screens={COACH_SCREENS} namespace="CoachHome" imageDir="/brand/coach-tour" stencil={COACH_STENCIL}>
        <section className="public-hero" aria-labelledby="public-hero-heading">
          <p className="public-hero-motto public-rise" style={riseDelay(0)}>{t("heroKicker")}</p>
          <h1 id="public-hero-heading" className="hero-title public-hero-title public-rise" style={riseDelay(70)} aria-label={t("heroTitle")}>
            <span>{t("heroLine1")}</span>
            <span>{t("heroLine2")}</span>
          </h1>
          <p className="public-hero-lead public-rise" style={riseDelay(140)}>{t("lead")}</p>
          <div className="public-hero-actions public-rise" style={riseDelay(210)}>
            {start}
            {/* The way back for fighters, in the same quiet style as the
                home page's door for coaches. */}
            <Link href="/fighters" className="public-hero-coach">
              <span className="public-hero-coach-ask">{t("fighterPrompt")}</span>
              <span className="public-hero-coach-go">
                {t("fighterLink")}
                <svg viewBox="0 0 20 20" width="16" height="16" aria-hidden="true">
                  <path d="M4 10h11m-4.5-4.5L15 10l-4.5 4.5" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
                </svg>
              </span>
            </Link>
          </div>
        </section>
      </LandingTour>

      <div className="coach-audiences">
        <section className="public-section-head public-rise" data-index="01" style={riseDelay(260)} aria-labelledby="coach-commercial-heading">
          <p className="kicker">{t("commercialKicker")}</p>
          <h2 id="coach-commercial-heading">{t("commercialTitle")}</h2>
          <p className="public-preview-lead">{t("commercialLead")}</p>
          <a className="coach-example-link" href="#coach-methods-heading">
            {t("commercialLink")} <span aria-hidden="true">&darr;</span>
          </a>
        </section>
        <section className="public-section-head public-rise" data-index="02" style={riseDelay(330)} aria-labelledby="coach-teams-heading">
          <p className="kicker">{t("teamsKicker")}</p>
          <h2 id="coach-teams-heading">{t("teamsTitle")}</h2>
          <p className="public-preview-lead">{t("teamsLead")}</p>
          <a className="coach-example-link" href="#coach-attention-heading">
            {t("teamsLink")} <span aria-hidden="true">&darr;</span>
          </a>
        </section>
      </div>

      {/* The switching question, answered: the coach's own programme, brought
          in and kept as written. A real desktop capture of the builder's month
          view (demo data) set in a laptop render, because coaches programme at
          a laptop; the phone tour already shows import and the week view. */}
      <section className="public-methods public-reveal" aria-labelledby="coach-methods-heading">
        <div className="public-section-head" data-index="03">
          <p className="kicker">{t("methodsKicker")}</p>
          <h2 id="coach-methods-heading">{t("methodsTitle")}</h2>
        </div>
        <div className="public-methods-copy">
          <p className="public-methods-lead">{t("methodsLead")}</p>
          <p>{t("methodsBody")}</p>
        </div>
        <figure className="public-methods-shot">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img
            src="/brand/coach-laptop-calendar-1200.webp"
            srcSet="/brand/coach-laptop-calendar-1200.webp 1200w, /brand/coach-laptop-calendar-2200.webp 2200w"
            sizes="(min-width: 1200px) 1210px, 128vw"
            width={1200}
            height={650}
            alt={t("methodsImageAlt")}
            loading="lazy"
            decoding="async"
          />
        </figure>
        <p className="public-methods-closing">{t("methodsClosing")}</p>
      </section>

      <section className="public-preview public-reveal" aria-labelledby="coach-attention-heading">
        <div className="public-section-head" data-index="04">
          <p className="kicker">{t("attentionKicker")}</p>
          <h2 id="coach-attention-heading">{t("attentionTitle")}</h2>
          <p className="public-preview-lead">{t("attentionLead")}</p>
        </div>
        <CoachAttentionCard
          label={t("attentionCardLabel")}
          heading={t("attentionHeading")}
          example={t("attentionExample")}
          rows={[
            { initials: "JM", name: "James M.", reason: t("attentionRocked"), tone: "concern", toneLabel: t("attentionConcern") },
            { initials: "DR", name: "Daniel R.", reason: t("attentionWeight"), tone: "caution", toneLabel: t("attentionCaution") },
            { initials: "AT", name: "Alex T.", reason: t("attentionMissed"), tone: "caution", toneLabel: t("attentionCaution") },
          ]}
        />
      </section>

      <LandingFeaturePanel
        id="coach-chasing"
        index="05"
        className="public-flex--four"
        kicker={t("chasingKicker")}
        title={t("chasingTitle")}
        lead={t("chasingLead")}
        items={benefits}
      />

      <section className="public-final-cta public-reveal" aria-labelledby="public-final-cta-heading">
        <div className="public-final-cta-copy">
          <h2 id="public-final-cta-heading">{t("finalTitle")}</h2>
          <p>{t("finalLead")}</p>
        </div>
        {start}
      </section>

      <nav className="public-footer-links" aria-label={home("footerLabel")}>
        <Link href={PRIVACY_HREF}>{home("footerPrivacy")}</Link>
        <Link href={TERMS_HREF}>{home("footerTerms")}</Link>
        <a href={`mailto:${SUPPORT_EMAIL}`}>{home("footerContact")}</a>
      </nav>
    </div>
  );
}
