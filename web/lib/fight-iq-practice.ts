// Fight IQ practice: daily sets, per-area accuracy and the results summary.
// Pure so it can be unit tested; the screen keeps the state on the device.

export const SET_SIZE = 5;
/** An area needs this many answers before it can be called best or weakest. */
export const MIN_AREA_ANSWERS = 2;

export type AreaScore = { category: string; label: string; correct: number; answered: number };
export type AreaSummary = { areas: AreaScore[]; best: AreaScore | null; workOn: AreaScore | null };

export function areaLabel(category: string): string {
  const words = category.replaceAll("_", " ").trim();
  return words ? words[0].toUpperCase() + words.slice(1) : "General";
}

/**
 * Accuracy per skill area from each question's latest result. Counts, never a
 * scaled score: "3 of 5" is honest about how little a handful of answers says.
 */
export function summariseAreas(
  questions: readonly { key: string; category: string }[],
  results: Readonly<Record<string, boolean>>,
): AreaSummary {
  const byArea = new Map<string, AreaScore>();
  for (const question of questions) {
    if (!(question.key in results)) continue;
    const area = byArea.get(question.category)
      ?? { category: question.category, label: areaLabel(question.category), correct: 0, answered: 0 };
    area.answered += 1;
    if (results[question.key]) area.correct += 1;
    byArea.set(question.category, area);
  }
  const rate = (area: AreaScore) => area.correct / area.answered;
  const areas = [...byArea.values()].sort((a, b) => rate(b) - rate(a) || b.answered - a.answered || a.label.localeCompare(b.label));
  const ranked = areas.filter(area => area.answered >= MIN_AREA_ANSWERS);
  const best = ranked[0] ?? null;
  const weakest = ranked.at(-1) ?? null;
  // Only name a weak area when it is genuinely behind the best one.
  const workOn = best && weakest && rate(weakest) < rate(best) ? weakest : null;
  return { areas, best, workOn };
}

/** The questions this athlete answered on `day`, in order, and how many of
 * them a dismissed set summary already covered ("Keep going"). */
export type DailyLog = { day: string; keys: string[]; seen?: number };

export function answeredToday(stored: DailyLog | null, day: string): string[] {
  return stored?.day === day ? stored.keys : [];
}

/** Today's log with one more answer. Starts fresh when the stored log is from
 * an earlier day, so a page left open past midnight begins a new set. */
export function appendToday(stored: DailyLog | null, day: string, key: string): DailyLog {
  return stored?.day === day ? { ...stored, keys: [...stored.keys, key] } : { day, keys: [key] };
}

/** Open on a set's summary only when a set just ended and it was not dismissed. */
export function shouldRest(stored: DailyLog | null, day: string): boolean {
  const keys = answeredToday(stored, day);
  const seen = stored?.day === day ? stored.seen ?? 0 : 0;
  return keys.length > 0 && keys.length % SET_SIZE === 0 && seen < keys.length;
}

/**
 * Where the athlete is in today's sets, from today's answers alone, so a reload
 * mid-set resumes the same set. `current` is answered when it ends the log.
 */
export function setProgress(todayKeys: readonly string[], current: string | null) {
  const answered = current !== null && todayKeys.at(-1) === current;
  const before = answered ? todayKeys.length - 1 : todayKeys.length;
  const start = Math.floor(before / SET_SIZE) * SET_SIZE;
  return {
    name: setName(start),
    position: before - start + 1,
    complete: answered && todayKeys.length % SET_SIZE === 0,
  };
}

/** The last finished set's answers, for its summary. */
export function lastSet(todayKeys: readonly string[]): string[] {
  if (!todayKeys.length) return [];
  return todayKeys.slice(Math.floor((todayKeys.length - 1) / SET_SIZE) * SET_SIZE);
}

/** The first set each day is "Today's set"; anything after is a bonus. */
export function setName(answeredBeforeThisSet: number): "Today's set" | "Bonus set" {
  return answeredBeforeThisSet < SET_SIZE ? "Today's set" : "Bonus set";
}

export function localDay(now: Date = new Date()): string {
  const pad = (value: number) => String(value).padStart(2, "0");
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
}

/** The athlete's calendar day in their saved timezone (the device's if unset
 * or unknown), so the daily set turns over at the athlete's midnight. */
export function athleteDay(timeZone: string | null | undefined, now: Date = new Date()): string {
  if (timeZone) {
    try {
      return new Intl.DateTimeFormat("en-CA", { timeZone, year: "numeric", month: "2-digit", day: "2-digit" }).format(now);
    } catch { /* unknown zone: fall back to the device */ }
  }
  return localDay(now);
}

/** Keep only saved answers that are still one of their question's options. */
export function validAnswers(
  saved: Readonly<Record<string, unknown>>,
  questions: readonly { key: string; options: readonly string[] }[],
): Record<string, string> {
  const kept: Record<string, string> = {};
  for (const question of questions) {
    const value = saved[question.key];
    if (typeof value === "string" && question.options.includes(value)) kept[question.key] = value;
  }
  return kept;
}

/** A full run's score plus the exact question set it was scored on. */
export type LastRun = { correct: number; total: number; signature?: string };

export function runSignature(scope: string, keys: readonly string[]): string {
  return `${scope}:${keys.join(",")}`;
}

/** Change against the previous run, only when both runs used the same questions. */
export function improvementLine(correct: number, total: number, signature: string, last: LastRun | null): string | null {
  if (!last || last.total !== total || last.signature !== signature) return null;
  const change = correct - last.correct;
  if (change > 0) return `Up ${change} on your last run.`;
  if (change < 0) return `${-change} fewer than your last run.`;
  return "Same as your last run.";
}

/** The summary emblem: a tick for half or better, otherwise the neutral mark. */
export function summaryOutcome(correct: number, answered: number): "correct" | "ready" {
  return answered > 0 && correct * 2 >= answered ? "correct" : "ready";
}


export type MarkerState = "correct" | "incorrect" | "current" | "upcoming";

/** The answers already given in the set the athlete is on (or just finished). */
export function currentSetKeys(todayKeys: readonly string[], current: string | null): string[] {
  const answered = current !== null && todayKeys.at(-1) === current;
  const before = answered ? todayKeys.length - 1 : todayKeys.length;
  return todayKeys.slice(Math.floor(before / SET_SIZE) * SET_SIZE);
}

/** Five markers: one per question in the set, filled in as each is answered. */
export function setMarkers(setKeys: readonly string[], results: Readonly<Record<string, boolean>>): MarkerState[] {
  return Array.from({ length: SET_SIZE }, (_, index) => {
    if (index < setKeys.length) return results[setKeys[index]] ? "correct" : "incorrect";
    return index === setKeys.length ? "current" : "upcoming";
  });
}

// Varied so a set does not repeat the same line five times.
const CORRECT_VERDICTS = ["Sharp read.", "Right call.", "Clean read.", "Spot on.", "That's the play."];
const INCORRECT_VERDICTS = ["Read. Adapt.", "Not this time.", "Reset. Go again.", "Close. Not quite.", "Bank the lesson."];

/** The result headline for the `turn`th question of a set (0 is the Watch's line). */
export function verdict(correct: boolean, turn = 0): string {
  const lines = correct ? CORRECT_VERDICTS : INCORRECT_VERDICTS;
  return lines[((turn % lines.length) + lines.length) % lines.length];
}

/** The set's one thing to take into training: the first miss's takeaway, or,
 * on a clean set, the last question's, framed as something to keep doing. */
export function setTakeaway<T extends { key: string; takeaway: string }>(
  setQuestions: readonly T[], results: Readonly<Record<string, boolean>>,
): { takeaway: string; missed: boolean } | null {
  const missed = setQuestions.find(question => !results[question.key]);
  if (missed) return { takeaway: missed.takeaway, missed: true };
  const last = setQuestions.at(-1);
  return last ? { takeaway: last.takeaway, missed: false } : null;
}


// Bank keys are "sport.style.number"; these read as words, never raw keys.
const SPORT_NAMES: Record<string, string> = { cross_sport: "Combat", mma: "MMA" };
const STYLE_NAMES: Record<string, string> = { generic: "All styles" };

/** The sport and style a question belongs to, for display ("Combat / All styles"). */
export function questionTag(key: string): { sport: string; style: string; number: string } {
  const [sport = "", style = "", number = ""] = key.split(".");
  const words = (value: string) => value.replaceAll("_", " ");
  return { sport: SPORT_NAMES[sport] ?? words(sport), style: STYLE_NAMES[style] ?? words(style), number };
}

/** A fresh random seed for a new run through the questions. */
export function newRunSeed(): number {
  return Math.floor(Math.random() * 2 ** 32);
}

/** The run's question order: shuffled by the run's seed, so every run (and
 * every athlete) gets a different order, while a reload mid-run keeps it.
 * Always shuffles from key order, so the result never depends on the order
 * passed in (a replay reshuffles an already shuffled list; a reload does not). */
export function shuffleForRun<T extends { key: string }>(items: readonly T[], seed: number): T[] {
  let state = seed >>> 0;
  const random = () => { // mulberry32
    state = (state + 0x6d2b79f5) >>> 0;
    let t = state;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 2 ** 32;
  };
  const shuffled = [...items].sort((a, b) => (a.key < b.key ? -1 : a.key > b.key ? 1 : 0));
  for (let i = shuffled.length - 1; i > 0; i--) {
    const j = Math.floor(random() * (i + 1));
    [shuffled[i], shuffled[j]] = [shuffled[j], shuffled[i]];
  }
  return shuffled;
}
