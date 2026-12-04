"use client";

import Link from "next/link";
import { useTranslations } from "next-intl";
import type { CSSProperties, ReactNode } from "react";

import { LandingFeaturePanel } from "@/components/landing-feature-panel";
import { LandingPreviewCard } from "@/components/landing-preview-card";
import { LandingTour } from "@/components/landing-tour";
import { UnlockGlitchText } from "@/components/unlock-glitch-text";
import { useRememberLanding } from "@/lib/landing-choice";
import { PRIVACY_HREF, SUPPORT_EMAIL, TERMS_HREF } from "@/lib/legal-documents";

// Staggers the landing entrance: each element fades up after its own delay.
const riseDelay = (ms: number) => ({ "--rise-delay": `${ms}ms` }) as CSSProperties;

// Line icons for the four fighter pillars: a clock (time), rising bars
// (progress), a target (smarter decisions), a page with an arrow in (bring
// your coach's programme). Decorative; the headings carry the meaning. Parts
// carry classes so each draws in once when the list is seen.
const LANDING_BENEFIT_ICONS: ReactNode[] = [
  <svg key="time" viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
    <circle className="icon-draw" pathLength={1} cx="12" cy="12" r="8.5" />
    <path className="icon-fade" d="M12 7.5V12l3 2" />
  </svg>,
  <svg key="progress" viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
    <path className="icon-draw" pathLength={1} d="M3.5 20.5h17" />
    <path className="icon-fade" d="M6.5 17v-3M11 17v-6M15.5 17V8.5M20 4.5l-4 2.5-3-1.5-4.5 3" />
  </svg>,
  <svg key="smarter" viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
    <circle className="icon-draw" pathLength={1} cx="12" cy="12" r="8.5" />
    <circle className="icon-draw" pathLength={1} cx="12" cy="12" r="4.5" />
    <path className="icon-fade" d="M12 12h.01" strokeWidth="2.6" />
  </svg>,
  <svg key="import" viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
    <path className="icon-draw" pathLength={1} d="M14 3H7a2.5 2.5 0 0 0-2.5 2.5v13A2.5 2.5 0 0 0 7 21h10a2.5 2.5 0 0 0 2.5-2.5V8.5L14 3Z" />
    <path className="icon-fade" d="M14 3v5.5h5.5M12 11v6M9.5 14.5 12 17l2.5-2.5" />
  </svg>,
];

/**
 * The fighter landing page, at /fighters. unlxck.com itself opens on the
 * coaches page for signed-out visitors; this page keeps the fighter pitch.
 *
 * `remember` is false on unlxck.com itself, which only shows the stored choice.
 */
export function FighterLanding({ remember = true }: Readonly<{ remember?: boolean }> = {}) {
  useRememberLanding("fighter", remember);
  const publicT = useTranslations("PublicHome");
  const landingBenefits = [1, 2, 3, 4].map((index) => ({
    title: publicT(`benefit${index}Title`),
    body: publicT(`benefit${index}Body`),
    icon: LANDING_BENEFIT_ICONS[index - 1],
  }));
  const heroLine2 = publicT("heroLine2");
  // English "Lxcked in." glitches its X once, echoing the motto; other
  // locales' lines have no X and render plainly.
  const heroX = heroLine2.indexOf("x");

  const getStartedLink = (
    <Link href="/signup" className="cta public-hero-cta">
      <span>{publicT("getStarted")}</span>
      <svg className="public-cta-arrow" viewBox="0 0 20 20" width="18" height="18" aria-hidden="true">
        <path d="M4 10h11m-4.5-4.5L15 10l-4.5 4.5" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
    </Link>
  );

  return (
    <div className="public-landing">
      <LandingTour>
        <section className="public-hero" aria-labelledby="public-hero-heading">
          <p className="public-hero-motto public-rise" style={riseDelay(0)}>
            <span className="sr-only">{publicT("heroKicker")}</span>
            <UnlockGlitchText text={publicT("heroKicker")} accentLength={6} delayMs={150} durationMs={1100} />
          </p>
          <h1
            id="public-hero-heading"
            className="hero-title public-hero-title public-rise"
            style={riseDelay(70)}
            aria-label={publicT("heroTitle")}
          >
            <span>{publicT("heroLine1")}</span>
            <span>
              {heroX < 0 ? (
                heroLine2
              ) : (
                <>
                  {heroLine2.slice(0, heroX)}
                  <span className="public-hero-x" data-char={heroLine2[heroX]}>
                    {heroLine2[heroX]}
                  </span>
                  {heroLine2.slice(heroX + 1)}
                </>
              )}
            </span>
          </h1>
          <p className="public-hero-lead public-rise" style={riseDelay(140)}>
            {publicT("lead")}
          </p>
          <div className="public-hero-actions public-rise" style={riseDelay(210)}>
            {getStartedLink}
            {/* The coaches' door: the question as a small kicker, the answer in
                the hero's condensed type, on a red rule. Opens the coaches
                page, which ends in signup with Coach already picked. */}
            <Link href="/coaches" className="public-hero-coach">
              <span className="public-hero-coach-ask">{publicT("coachPrompt")}</span>
              <span className="public-hero-coach-go">
                {publicT("coachLink")}
                <svg viewBox="0 0 20 20" width="16" height="16" aria-hidden="true">
                  <path d="M4 10h11m-4.5-4.5L15 10l-4.5 4.5" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
                </svg>
              </span>
            </Link>
          </div>
        </section>
      </LandingTour>

      <section className="public-preview" aria-labelledby="public-preview-heading">
        <div className="public-section-head public-rise" data-index="01" style={riseDelay(260)}>
          <p className="kicker">{publicT("previewKicker")}</p>
          <h2 id="public-preview-heading">{publicT("previewTitle")}</h2>
          <p className="public-preview-lead">{publicT("previewLead")}</p>
        </div>
        <LandingPreviewCard className="public-rise" style={riseDelay(330)} />
      </section>

      <LandingFeaturePanel
        id="public-flex"
        className="public-flex--four"
        kicker={publicT("flexKicker")}
        title={publicT("flexTitle")}
        items={landingBenefits}
      />

      <section className="public-final-cta public-reveal" aria-labelledby="public-final-cta-heading">
        <div className="public-final-cta-copy">
          <h2 id="public-final-cta-heading">{publicT("finalTitle")}</h2>
          <p>{publicT("finalLead")}</p>
        </div>
        {getStartedLink}
      </section>

      <nav className="public-footer-links" aria-label={publicT("footerLabel")}>
        <Link href={PRIVACY_HREF}>{publicT("footerPrivacy")}</Link>
        <Link href={TERMS_HREF}>{publicT("footerTerms")}</Link>
        <a href={`mailto:${SUPPORT_EMAIL}`}>{publicT("footerContact")}</a>
      </nav>
    </div>
  );
}
