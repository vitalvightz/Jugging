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

/** The questions this athlete answered on `day`, in order. */
export type DailyLog = { day: string; keys: string[] };

export function answeredToday(stored: DailyLog | null, day: string): string[] {
  return stored?.day === day ? stored.keys : [];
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
