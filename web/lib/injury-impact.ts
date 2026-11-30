// Functional impact is an athlete report, not a medical diagnosis. These bands
// adapt it to the existing API; injury type, red flags and follow-ups still apply.
export const INJURY_IMPACT_OPTIONS = [
  { value: "not_limiting", label: "Not limiting me", guidedSeverity: "low", flagSeverity: "mild" },
  { value: "limiting", label: "Limiting me", guidedSeverity: "moderate", flagSeverity: "moderate" },
  { value: "cant_train", label: "Can’t train normally", guidedSeverity: "high", flagSeverity: "severe" },
] as const;
export type InjuryImpact = (typeof INJURY_IMPACT_OPTIONS)[number]["value"];

export function readInjuryImpact(text: string) {
  const value = text.match(/\[training_impact:(not_limiting|limiting|cant_train)\]/)?.[1];
  return INJURY_IMPACT_OPTIONS.find((option) => option.value === value);
}

export function writeInjuryImpact(text: string, impact: InjuryImpact | "") {
  const cleaned = text.replace(/\s?\[training_impact:[^\]]*\]/g, "").trim();
  return [cleaned, impact ? `[training_impact:${impact}]` : ""].filter(Boolean).join(" ");
}

export type InjuryImpactRise = { from_impact: InjuryImpact; to_impact: InjuryImpact; changed_at: string };

const RISE_DAY_FORMAT = new Intl.DateTimeFormat("en-GB", { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" });

/** "Impact up since Sat 28 Nov: Not limiting me → Limiting me". A flag only. */
export function injuryImpactRiseText(rise: InjuryImpactRise): string {
  const label = (value: InjuryImpact) => INJURY_IMPACT_OPTIONS.find(option => option.value === value)?.label ?? value;
  const date = new Date(rise.changed_at);
  const since = Number.isNaN(date.getTime()) ? "" : ` since ${RISE_DAY_FORMAT.format(date).replace(",", "")}`;
  return `Impact up${since}: ${label(rise.from_impact)} → ${label(rise.to_impact)}`;
}
