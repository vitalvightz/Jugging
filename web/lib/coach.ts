import { describeCutStatus } from "./weight-cut-status.ts";
export type Connection = {
  id: string;
  coach_id: string;
  athlete_id: string | null;
  invited_email: string;
  coach_name: string;
  status: "pending" | "accepted";
  share_recovery?: boolean;
  share_injuries?: boolean;
  share_weight?: boolean;
  allow_session_logging?: boolean;
  // Photos, videos and voice notes on logged work: a separate choice, off by default.
  share_media?: boolean;
  // The athlete's own health-data consent; only on the athlete's own rows.
  health_consent?: boolean | null;
};
export type CoachSession = {
  id: string;
  title?: string | null;
  session_id?: string;
  plan_id?: string;
  day: string;
  type: string;
  status: string;
  source: string;
  /** Logged (external) sessions only. */
  sport?: string | null;
  rpe?: number | null;
  effort?: string;
  duration?: number;
  recorded_at: string;
};
export type Recovery = {
  recorded_at?: string;
  day: string;
  sleep?: string;
  body?: string;
  readiness?: number;
  fatigue?: number;
  sleep_quality?: number;
  source: string;
};
export type Fighter = {
  can_leave_feedback?: boolean;
  age?: number | null;
  technical_style?: string[];
  tactical_style?: string[];
  stance?: string | null;
  record?: string | null;
  last_training?: { day: string; activity: string } | null;
  id: string;
  connection_id: string;
  name: string;
  avatar_url: string | null;
  sport: string | null;
  today: string;
  timezone: string;
  fight_date: string | null;
  plan_id: string | null;
  plan_name: string | null;
  share_recovery: boolean;
  share_injuries: boolean;
  share_weight: boolean;
  allow_session_logging?: boolean;
  schedule: { day: string; id: string; type: string; title: string }[];
  sparring_reports?: {
    id: string;
    day: string;
    intensity: string;
    rounds: number;
    round_seconds: number | null;
    head_contact: string | null;
    rocked: boolean | null;
  }[];
  sessions: CoachSession[];
  recovery: Recovery[] | null;
  injuries:
    | {
        id: string;
        body_area: string;
        severity: string;
        status: string;
        updated_at: string;
      }[]
    | null;
};

// Use the existing session token explicitly. No persisted coach-data cache and
// no service-role key: the database checks the actor and current consent.
export async function coachRpc<T>(
  token: string,
  name: string,
  body: object = {},
): Promise<T> {
  const response = await fetch(
    `${process.env.NEXT_PUBLIC_SUPABASE_URL}/rest/v1/rpc/${name}`,
    {
      method: "POST",
      cache: "no-store",
      headers: {
        "Content-Type": "application/json",
        apikey: process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY ?? "",
        Authorization: `Bearer ${token}`,
      },
      body: JSON.stringify(body),
    },
  );
  if (!response.ok) {
    throw new Error(
      response.status === 401 || response.status === 403
        ? "Access unavailable."
        : "Something went wrong. Please retry.",
    );
  }
  return response.json() as Promise<T>;
}
// A pending invite only connects when the athlete signs in with the invited
// email and accepts, so the shared message says exactly that. The link is a
// plain app path: it carries no token and grants nothing on its own.
export function coachInviteShare(connection: Pick<Connection, "coach_name" | "invited_email">, origin: string) {
  const url = `${origin.replace(/\/+$/, "")}/settings/coach-access`;
  const coach = connection.coach_name?.trim() || "Your coach";
  const text = `${coach} invited you to connect on UNLXCK so they can follow your training. Sign in with ${connection.invited_email} and tap Accept: ${url}`;
  return { url, text, whatsapp: `https://wa.me/?text=${encodeURIComponent(text)}` };
}
export function formatList(items: string[]): string {
  return items.length < 2
    ? (items[0] ?? "")
    : `${items.slice(0, -1).join(", ")} and ${items[items.length - 1]}`;
}

const HEALTH_SHARING = [
  ["share_weight", "weight"],
  ["share_recovery", "recovery"],
  ["share_injuries", "injuries"],
] as const;

// What an accepted connection shares right now: the athlete's choice for this
// coach, limited by their own health-data consent. Training is always shared.
// Connections accepted before weight sharing existed have not agreed to it.
export function connectionSharing(connection: Connection) {
  const healthOff = connection.health_consent === false;
  const granted = HEALTH_SHARING.filter(
    ([key]) => connection[key] === true,
  ).map(([, label]) => label);
  const missing = HEALTH_SHARING.filter(
    ([key]) => connection[key] !== true,
  ).map(([, label]) => label);
  const paused = formatList(healthOff ? granted : []);
  return {
    label: `Sharing ${formatList(["training", ...(healthOff ? [] : granted)])}`,
    // Shown under the label when anything is withheld, or null.
    note: paused
      ? `${paused[0].toUpperCase()}${paused.slice(1)} paused while health-data consent is off.`
      : !healthOff && missing.length
        ? `Not sharing ${formatList(missing)}.`
        : null,
    // Categories the athlete can still choose to share with this coach.
    missing: healthOff ? [] : missing,
  };
}

export function dayOffset(day: string, offset: number): string {
  const date = new Date(`${day}T12:00:00Z`);
  date.setUTCDate(date.getUTCDate() + offset);
  return date.toISOString().slice(0, 10);
}
export function weekStart(day: string): string {
  const weekday = new Date(`${day}T12:00:00Z`).getUTCDay();
  return dayOffset(day, -((weekday + 6) % 7));
}
export function completed(session: CoachSession): boolean {
  return session.status === "done" || session.status === "modified";
}
export function fighterSummary(fighter: Fighter) {
  const { today } = fighter;
  const recent = dayOffset(today, -6);
  const monday = weekStart(today);
  const latest = fighter.share_recovery ? fighter.recovery?.[0] : undefined;
  const injuries = fighter.share_injuries ? fighter.injuries : null;
  const stale = latest && latest.day < recent;
  // A single flat day is normal variation; fatigue 4/5+ is a concern.
  const tired = (latest?.fatigue ?? 0) >= 4;
  const poorSleep = latest?.sleep === "poor";
  const recoveryConcern =
    latest &&
    !stale &&
    (poorSleep ||
      tired ||
      (latest.readiness !== undefined && latest.readiness <= 2) ||
      (latest.sleep_quality !== undefined && latest.sleep_quality <= 2));
  const weekSessions = fighter.sessions.filter(
    (s) => completed(s) && s.day >= monday && s.day <= today,
  ).length;
  return {
    weekSessions,
    active:
      weekSessions > 0 ||
      Boolean(
        fighter.sparring_reports?.some((s) => s.rounds > 0 && s.day >= monday),
      ),
    // The reason a coach should look at this fighter, or null.
    attention: injuries?.length
      ? `${injuries.length} open injury ${injuries.length === 1 ? "flag" : "flags"}`
      : fighter.share_injuries && fighter.sparring_reports?.some(
            (s) => s.day >= recent && (s.rocked || s.head_contact === "heavy"),
          )
        ? "Contact concern reported"
        : !recoveryConcern
          ? null
          : poorSleep && (tired || latest.body === "flat")
            ? "Poor sleep and fatigue reported"
            : poorSleep
              ? "Poor sleep reported"
              : tired
                ? "Fatigue reported"
                : "Low recovery reported",
    recovery: !fighter.share_recovery
      ? "Not shared"
      : !latest
        ? "No check-in"
        : stale
          ? "Older check-in"
          : recoveryConcern
            ? "Recovery concern"
            : "No concern reported",
    upcoming: Boolean(fighter.fight_date && fighter.fight_date >= today),
  };
}
export function humanize(value: string | null | undefined): string {
  return value
    ? value.replaceAll("_", " ").replace(/^./, (s) => s.toUpperCase())
    : "Not recorded";
}

// Keep source readings separate while presenting each calendar date once.
export function groupCoachCheckIns(rows: readonly Recovery[]) {
  const days = new Map<string, Recovery[]>();
  for (const row of [...rows].sort((a, b) => b.day.localeCompare(a.day) || ((Date.parse(b.recorded_at ?? "") || 0) - (Date.parse(a.recorded_at ?? "") || 0)))) {
    const readings = days.get(row.day) ?? [];
    readings.push(row); days.set(row.day, readings);
  }
  return [...days].map(([day, readings]) => ({ day, readings }));
}
export type RecoveryTone = "good" | "caution" | "concern" | "unknown";
export function coachRecoveryTone(field: string, value: string | number | undefined): RecoveryTone {
  if (typeof value === "string") {
    if (["good", "normal", "sharp"].includes(value)) return "good";
    if (["okay", "flat", "tired", "mild", "moderate"].includes(value)) return "caution";
    if (["poor", "severe"].includes(value)) return "concern";
    return "unknown";
  }
  if (typeof value !== "number" || !Number.isFinite(value) || value < 1 || value > 5) return "unknown";
  if (field === "fatigue") return value >= 4 ? "concern" : value === 3 ? "caution" : "good";
  if (field === "sleep_quality") return value <= 2 ? "concern" : value === 3 ? "caution" : "good";
  return value <= 2 ? "concern" : value === 3 ? "caution" : "good";
}
export function coachCheckInValues(readings: readonly Recovery[]) {
  const labels = { sleep: "Sleep", body: "Body", readiness: "Readiness", fatigue: "Fatigue", sleep_quality: "Sleep quality" } as const;
  const values = new Map<string, { label: string; tone: RecoveryTone }>();
  const seenFields = new Set<string>();
  const seenValues = new Set<string>();
  for (const reading of readings) for (const field of Object.keys(labels) as (keyof typeof labels)[]) {
    const value = reading[field];
    if (value == null) continue;
    const key = `${field}:${value}`;
    if (seenValues.has(key)) continue;
    seenValues.add(key);
    const prefix = seenFields.has(field) ? `Earlier ${labels[field].toLowerCase()}` : labels[field];
    seenFields.add(field);
    const label = `${prefix}: ${typeof value === "number" ? `${value}/5` : humanize(value)}`;
    values.set(label, { label, tone: coachRecoveryTone(field, value) });
  }
  return [...values.values()];
}

export type CoachConcern = { id: string; tone: "concern" | "caution" | "unknown"; category: "weight" | "contact" | "injury" | "recovery" | "adherence" | "load"; reason: string; section: string };

// A recorded risk and the freshness of its inputs are separate facts. Keep a
// severe assessment visible even when the underlying weight needs updating.
export function coachCutStatus(weight: import("./api-schema.generated").CoachFighterWeight | null, today: string) {
  if (!weight?.shared || !weight.cut_assessment) return null;
  const status = describeCutStatus(weight.cut_assessment);
  if (status?.tone === "red") return status;
  const recorded = weight.current_weight_recorded_at?.slice(0, 10);
  // Same seven-day recent-data window used by the coach recovery overview.
  if (!recorded || recorded < dayOffset(today, -6) || recorded > today) return { label: "Unknown", tone: "unknown" as const, detail: "Current weight needs updating." };
  return status ?? { label: "Unknown", tone: "unknown" as const, detail: "Fight date, current weight or target is missing." };
}

// When a past date is shown in a concern, say it the way a coach would.
function ago(day: string, today: string): string {
  const days = Math.round((Date.parse(`${today}T12:00:00Z`) - Date.parse(`${day}T12:00:00Z`)) / 86_400_000);
  return days <= 0 ? "today" : days === 1 ? "yesterday" : `${days} days ago`;
}

// The check-in values that are a concern on their own. Middle values (sleep
// "okay", 3/5) and a single flat day are normal variation, not an alert.
const CHECK_IN_ALERTS: Record<string, (value: string | number) => string | null> = {
  sleep: value => value === "poor" ? "Poor sleep" : null,
  sleep_quality: value => typeof value === "number" && value <= 2 ? `Sleep ${value}/5` : null,
  readiness: value => typeof value === "number" && value <= 2 ? `Readiness ${value}/5` : null,
  fatigue: value => typeof value === "number" && value >= 4 ? `Fatigue ${value}/5` : null,
};
export function checkInAlerts(readings: readonly Recovery[]): string[] {
  const found = new Set<string>();
  for (const reading of readings) for (const [field, alert] of Object.entries(CHECK_IN_ALERTS)) {
    const value = reading[field as keyof Recovery];
    const label = value == null ? null : alert(value as string | number);
    if (label) found.add(label);
  }
  return [...found];
}
// A low day for a trend: any alert, or the body reported flat.
function lowDay(readings: readonly Recovery[]): boolean {
  return checkInAlerts(readings).length > 0 || readings.some(row => row.body === "flat");
}

// Sessions that count as training load: completed work, by day.
function loadSessions(f: Fighter, from: string, to: string): number {
  return f.sessions.filter(s => completed(s) && s.day >= from && s.day <= to).length;
}

const FINAL_WEEKS = 28;

export function coachConcerns(f: Fighter, weight: import("./api-schema.generated").CoachFighterWeight | null): CoachConcern[] {
  const concerns: CoachConcern[] = [];
  const week = dayOffset(f.today, -6);
  const fightIn = f.fight_date && f.fight_date >= f.today
    ? Math.round((Date.parse(`${f.fight_date}T12:00:00Z`) - Date.parse(`${f.today}T12:00:00Z`)) / 86_400_000) : null;
  const finalWeeks = fightIn != null && fightIn <= FINAL_WEEKS;
  const canAssessWeight = f.share_weight && (f.age == null || f.age >= 18);
  const cut = canAssessWeight ? coachCutStatus(weight, f.today) : null;
  // A failed weight read is a loading problem, not something about the
  // fighter; the weight section says "Unavailable". Unknown cut safety only
  // matters in the final weeks before a fight.
  const daysOut = weight?.cut_assessment?.days_until_fight;
  if (cut && (cut.tone === "red" || cut.tone === "amber")) {
    concerns.push({ id: "weight", category: "weight", tone: cut.tone === "red" ? "concern" : "caution", reason: `${cut.label}${daysOut != null ? ` · ${daysOut === 1 ? "1 day" : `${daysOut} days`} to fight` : ""}`, section: "fight-weight" });
  } else if (cut?.tone === "unknown" && (finalWeeks || (daysOut != null && daysOut <= FINAL_WEEKS))) {
    concerns.push({ id: "weight", category: "weight", tone: "unknown", reason: "Weight needs updating", section: "fight-weight" });
  }
  if (f.share_injuries) {
    const recentSparring = dayOffset(f.today, -2);
    for (const report of f.sparring_reports ?? []) {
      if (report.day < week || report.day > f.today) continue;
      if (!report.rocked && report.head_contact !== "heavy") {
        if (report.intensity === "hard" && report.day >= recentSparring) {
          concerns.push({ id: `contact:${report.id}`, category: "contact", tone: "caution", reason: `Hard sparring ${ago(report.day, f.today)}`, section: "sparring" });
        }
        continue;
      }
      concerns.push({ id: `contact:${report.id}`, category: "contact", tone: "concern", reason: `${report.rocked ? "Rocked in sparring" : "Heavy head contact"} · ${ago(report.day, f.today)}`, section: "sparring" });
    }
    for (const injury of f.injuries ?? []) {
      if (["resolved", "closed", "healed"].includes(injury.status)) continue;
      const tone = coachRecoveryTone("injury", injury.severity);
      concerns.push({ id: `injury:${injury.id}`, category: "injury", tone: tone === "good" ? "unknown" : tone, reason: [`${humanize(injury.body_area)} injury`, injury.severity ? humanize(injury.severity) : null, injury.status === "monitoring" ? "Monitoring" : null].filter(Boolean).join(" · "), section: "recovery" });
    }
  }
  if (f.share_recovery) {
    const days = groupCoachCheckIns((f.recovery ?? []).filter(row => row.day <= f.today));
    const recent = days.filter(row => row.day >= week);
    const low = recent.filter(row => lowDay(row.readings));
    // A run of low days says more than any one reading, but never hides one.
    if (low.length >= 3) concerns.push({ id: "recovery:trend", category: "recovery", tone: "concern", reason: `Low recovery · ${low.length} of ${recent.length} check-ins`, section: "recovery" });
    // Keep a recent alert even when a later check-in is normal.
    for (const day of recent) {
      const alerts = checkInAlerts(day.readings);
      if (alerts.length) concerns.push({ id: `recovery:${day.day}`, category: "recovery", tone: "concern", reason: `${alerts.slice(0, 2).join(", ")} · ${ago(day.day, f.today)}`, section: "recovery" });
    }
    // Missing check-ins are only worth chasing in the final weeks of a camp.
    if (!recent.length && finalWeeks) concerns.push({ id: "recovery:unknown", category: "recovery", tone: "unknown", reason: "No check-in this week", section: "recovery" });
  }
  // Two or more planned sessions skipped in a week is a pattern; one is not.
  // Only sessions of the active plan count, and when the plan schedule is
  // loaded (the profile), only ones scheduled on that day.
  const skipped = f.sessions.filter(s => s.status === "skipped" && s.source !== "external" && s.day >= week && s.day <= f.today
    && Boolean(s.session_id) && Boolean(f.plan_id) && s.plan_id === f.plan_id
    && (!f.schedule.length || f.schedule.some(planned => planned.id === s.session_id && planned.day === s.day)));
  if (skipped.length >= 2) concerns.push({ id: "adherence:week", category: "adherence", tone: "caution", reason: `${skipped.length} planned sessions skipped`, section: "training-history" });
  // A training frequency spike: this week well above the fighter's usual
  // week. Needs four weeks of history (35 days in all; the roster read returns
  // 56) so a new athlete's first week is never a spike.
  const thisWeek = loadSessions(f, week, f.today);
  const history = [1, 2, 3, 4].map(n => loadSessions(f, dayOffset(week, -7 * n), dayOffset(week, -7 * n + 6)));
  const usual = history.reduce((a, b) => a + b, 0) / history.length;
  if (history.every(n => n > 0) && usual >= 2 && thisWeek >= usual * 1.5 && thisWeek - usual >= 2) {
    concerns.push({ id: "load:spike", category: "load", tone: "caution", reason: `Training frequency spike · ${thisWeek} vs ${Math.round(usual)} usual`, section: "weekly" });
  }
  return concerns.sort(compareCoachConcerns);
}

// Which concern leads, for the coach's current view.
export function compareConcernsForMode(mode: "technical" | "sc") {
  const order = mode === "technical"
    ? { contact: 0, injury: 1, weight: 2, recovery: 3, adherence: 4, load: 5 }
    : { weight: 0, injury: 1, contact: 2, recovery: 3, load: 4, adherence: 5 };
  const severity = { concern: 0, caution: 1, unknown: 2 };
  return (a: CoachConcern, b: CoachConcern) => severity[a.tone] - severity[b.tone] || order[a.category] - order[b.category];
}
// S&C-only signals (load, skipped sessions) stay off a technical coach's list;
// safety signals show in both views.
export function concernsForMode(concerns: readonly CoachConcern[], mode: "technical" | "sc"): CoachConcern[] {
  return concerns.filter(c => mode === "sc" || (c.category !== "load" && c.category !== "adherence"))
    .sort(compareConcernsForMode(mode));
}

export function compareCoachConcerns(a: CoachConcern, b: CoachConcern): number {
  const severity = { concern: 0, caution: 1, unknown: 2 };
  const category = { weight: 0, contact: 1, injury: 2, recovery: 3, load: 4, adherence: 5 };
  return severity[a.tone] - severity[b.tone] || category[a.category] - category[b.category];
}
