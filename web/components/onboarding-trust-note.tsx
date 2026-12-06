import { TRUST_INTRO_HEADING, TRUST_POINTS } from "@/lib/trust-copy";

/**
 * Explains what the camp is built from, how check-ins adjust sessions, and
 * where athletes can see why a session changed.
 */
export function OnboardingTrustNote() {
  return (
    <details className="onboarding-trust-note">
      <summary className="onboarding-trust-summary" id="onboarding-trust-heading">
        {TRUST_INTRO_HEADING}
      </summary>
      <ul className="onboarding-trust-points" aria-labelledby="onboarding-trust-heading">
        {TRUST_POINTS.map((point) => (
          <li key={point.title} className="onboarding-trust-point">
            <p className="onboarding-trust-point-title">{point.title}</p>
            <p className="onboarding-trust-point-body">{point.body}</p>
          </li>
        ))}
      </ul>
    </details>
  );
}
