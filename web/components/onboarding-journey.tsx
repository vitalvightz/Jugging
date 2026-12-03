"use client";

import { useTranslations } from "next-intl";

import styles from "./onboarding-journey.module.css";

export type JourneyStep = 1 | 2 | 3;
export type JourneyRole = "athlete" | "coach";

const STEP_KEYS = ["access", "account", "start"] as const;

function stepLabel(t: ReturnType<typeof useTranslations<"Journey">>, index: number, role: JourneyRole) {
  const key = STEP_KEYS[index];
  return key === "start" && role === "coach" ? t("steps.fighters") : t(`steps.${key}`);
}

/** Phone and tablet: one line saying where the person is in signup. */
export function JourneyProgress({ step, role = "athlete" }: { step: JourneyStep; role?: JourneyRole }) {
  const t = useTranslations("Journey");
  return <div className={styles.progress}>
    <p className={styles.progressText}>
      <span>{t("stepOf", { step, total: STEP_KEYS.length })}</span>
      <span aria-hidden="true">·</span>
      <span className={styles.progressName}>{stepLabel(t, step - 1, role)}</span>
    </p>
    <div className={styles.bars} aria-hidden="true">
      {STEP_KEYS.map((key, index) => <span key={key} data-state={index + 1 < step ? "done" : index + 1 === step ? "current" : "upcoming"} />)}
    </div>
  </div>;
}

/** Desktop: the left column of signup, saying what the app does for this role
 * and listing all three steps. Hidden below the desktop breakpoint. */
export function JourneyAside({ step, role = "athlete" }: { step: JourneyStep; role?: JourneyRole }) {
  const t = useTranslations("Journey");
  const points = role === "coach"
    ? [t("coachPoint1"), t("coachPoint2"), t("coachPoint3")]
    : [t("athletePoint1"), t("athletePoint2"), t("athletePoint3"), t("athletePoint4")];
  // A plain block, not an <aside>: it sits inside the page's main landmark.
  return <div className={styles.aside}>
    <p className={styles.brand}>UNLXCK</p>
    <p className={styles.asideTitle}>{role === "coach" ? t("coachTitle") : t("athleteTitle")}</p>
    <ul className={styles.points}>
      {points.map(point => <li key={point}>
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m5 12.5 4.5 4.5L19 7.5" /></svg>
        <span>{point}</span>
      </li>)}
    </ul>
    <ol className={styles.steps}>
      {STEP_KEYS.map((key, index) => {
        const state = index + 1 < step ? "done" : index + 1 === step ? "current" : "upcoming";
        return <li key={key} data-state={state} aria-current={state === "current" ? "step" : undefined}>
          <span className={styles.stepNumber} aria-hidden="true">{state === "done" ? "✓" : index + 1}</span>
          <span>{stepLabel(t, index, role)}</span>
        </li>;
      })}
    </ol>
  </div>;
}
