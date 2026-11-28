"use client";

import { useContext } from "react";

import { XpContext } from "@/components/xp-provider";
import { resolveXpLevel } from "@/lib/xp";
import styles from "./today-completion-card.module.css";

/**
 * The moment after today's session is logged: what was done and what it
 * earned, before the next session takes over the page. Reads XP only when the
 * provider is present, so Today still renders the accomplishment without it.
 */
export function TodayCompletionCard({ trainingDay, sessionTitle }: {
  trainingDay: string;
  sessionTitle?: string;
}) {
  const xp = useContext(XpContext);
  const progress = xp?.isHydrated ? xp.progress : null;
  const earnedForSession = (progress?.state.recentAwards ?? [])
    .filter((award) => award.action === "planned_session_completed" && (award.calendarDate ?? award.awardedAt.slice(0, 10)) === trainingDay)
    .reduce((total, award) => total + award.amount, 0);
  const level = progress ? resolveXpLevel(progress.state.totalXp) : null;
  const week = progress?.currentWeek;

  return (
    <section className={styles.card} aria-labelledby="today-complete-heading">
      <span className={styles.badge} aria-hidden="true">✓</span>
      <div className={styles.text}>
        <h2 id="today-complete-heading" className={styles.title}>Session complete</h2>
        {sessionTitle ? <p className={styles.session}>{sessionTitle}</p> : null}
      </div>
      {earnedForSession > 0 ? <p className={styles.xp}>+{earnedForSession} XP</p> : null}
      {level || (week && week.plannedSessions > 0) ? (
        <dl className={styles.stats}>
          {week && week.plannedSessions > 0 ? (
            <div>
              <dt>This week</dt>
              <dd>{week.completedSessions} of {week.plannedSessions} sessions</dd>
            </div>
          ) : null}
          {level ? (
            <div>
              <dt>Level {level.currentLevel.level}</dt>
              <dd>
                {level.nextLevel ? `${level.xpRemaining} XP to level ${level.nextLevel.level}` : level.currentLevel.title}
              </dd>
            </div>
          ) : null}
        </dl>
      ) : null}
      {level?.nextLevel ? (
        <div className={styles.track} role="progressbar" aria-label="Level progress"
          aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(level.percentage)}>
          <span style={{ width: `${level.percentage}%` }} />
        </div>
      ) : null}
    </section>
  );
}
