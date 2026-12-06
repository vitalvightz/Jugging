import Link from "next/link";
import type { TodayCommandView } from "@/lib/types";
import { DailyWatchPreview } from "./today/daily-watch-preview";
import styles from "./home-fight-iq.module.css";

const ACTIVITIES = [
  { id: "myth_or_fact", title: "Myth or Fact", label: "Quick quiz", icon: "m3 5 6 6m0-6-6 6m9 4 3 3 6-7" },
  { id: "did_you_know", title: "Did You Know", label: "Daily insight", icon: "M5 3h14v18H5zM8 7h8m-8 4h8m-8 4h5" },
  { id: "tactical_watch", title: "Tactical Watch", label: "Film study", icon: "M3 5h18v14H3zM10 9l5 3-5 3z" },
] as const;

function TileContent({ activity, label }: { activity: typeof ACTIVITIES[number]; label: string }) {
  return <>
    <svg className={styles.tileIcon} viewBox="0 0 24 24" aria-hidden="true"><path d={activity.icon} /></svg>
    <span className={styles.tileCopy}>
      <strong>{activity.title}</strong>
      <span>{label}</span>
    </span>
  </>;
}

export function HomeFightIQ({ today, athleteId, setupHref }: {
  today?: TodayCommandView["today"];
  athleteId: string;
  setupHref?: string;
}) {
  return (
    <section className={styles.section} data-home-fight-iq aria-label="Fight IQ and Watch activities">
      <Link className={styles.challenge} href="/fight-iq">
        <svg className={styles.target} viewBox="0 0 32 32" aria-hidden="true">
          <circle cx="16" cy="16" r="10" /><circle cx="16" cy="16" r="4" />
          <path d="M16 2v7m0 14v7M2 16h7m14 0h7" />
        </svg>
        <span className={styles.challengeCopy}>
          <strong>Fight IQ</strong>
          <span>Play today’s challenge</span>
        </span>
        <svg className={styles.arrow} viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12h14m-5-5 5 5-5 5" /></svg>
      </Link>
      <h2 className={styles.heading}>Watch activities</h2>
      <div className={styles.grid}>
        {ACTIVITIES.map(activity => {
          const watch = today?.watch_activities?.[activity.id];
          const href = setupHref ?? (watch && !today?.daily_watch_unlocked ? "/today#today-checkin" : undefined);
          if (href) {
            return <Link key={activity.id} className={styles.tile} href={href}>
              <TileContent activity={activity} label={setupHref ? "Needs a plan" : "Check in"} />
            </Link>;
          }
          if (!watch) {
            return <div key={activity.id} className={styles.tile} aria-disabled="true">
              <TileContent activity={activity} label="Unavailable" />
            </div>;
          }
          return <DailyWatchPreview key={`${athleteId}:${today?.training_day}:${watch.education?.key ?? activity.id}`}
            watch={watch} day={today?.training_day} athleteId={athleteId} locked={false}
            dialogTitle={activity.title} closeLabel="Back to Home"
            renderTrigger={(open, studied) => (
              <button type="button" className={styles.tile} data-studied={studied || undefined} onClick={open}>
                <TileContent activity={activity} label={studied ? "Completed" : activity.label} />
              </button>
            )} />;
        })}
      </div>
    </section>
  );
}
