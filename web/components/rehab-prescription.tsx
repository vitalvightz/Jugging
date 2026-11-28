import type { ReactNode } from "react";
import type { StructuredBlock } from "@/lib/types";
import { getRehabExerciseGuide, getRehabQuickGuide, REHAB_RANGES, rehabRestrictionText } from "@/lib/rehab-exercise-guide";

/** Rehab stop_rules also contain dose/range limits, not only symptom triggers. */
export function RehabExerciseLimits({ rules, compact = false }: { rules: string[]; compact?: boolean }) {
  // The guide closes like a plan exercise card: the red stop label over its list.
  if (compact) return <div className="sp-block-aside rehab-guide-safety" data-kind="stop">
    <span className="sp-stat-label">Safety limits</span>
    <ul className="sp-cues">{rules.map(rule => <li key={rule}>{rule}</li>)}</ul>
  </div>;
  return <div className="ex-detail-stop">
    <svg viewBox="0 0 24 24" aria-hidden="true">
      <path d="M12 9v4M12 17h.01M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z" />
    </svg>
    <div><span className="sp-stat-label">Exercise limits</span>
      <ul className="sp-cues">{rules.map(rule => <li key={rule}>{rule}</li>)}</ul>
    </div>
  </div>;
}

/** Display the approved fields only; never derive a dose from bank metadata. */
export function RehabPrescription({ block, compact = false }: { block: StructuredBlock; compact?: boolean }) {
  if (block.block_type !== "rehab") return null;
  const equipment = block.drill_snapshot?.equipment;
  const words = (value: string) => value.replaceAll("_", " ");
  // The guide's aside lines read as sentences ("Wall", not "wall").
  const sentence = (value: string) => compact ? value.charAt(0).toUpperCase() + value.slice(1) : value;
  const resistance = block.resistance?.mode === "bodyweight" ? "Bodyweight only · no added resistance"
    : block.resistance?.mode === "external_kg" && typeof block.resistance.kg === "number"
      ? `${block.resistance.kg} kg` : null;
  const rows = [
    ...(!compact && block.dose && Object.keys(block.dose).length === 0
      ? [{ label: "Prescription", text: "Self-paced · follow the instructions above" }] : []),
    ...(equipment ? [{ label: "Equipment", text: equipment.length ? sentence(equipment.map(words).join(", ")) : "No equipment needed" }] : []),
    ...(resistance ? [{ label: "Resistance", text: resistance }] : []),
    ...(block.range_choice ? [{ label: "Range", text: REHAB_RANGES[block.range_choice] ?? words(block.range_choice) }] : []),
    ...(!compact && block.frequency === "daily" ? [{ label: "Frequency", text: "Once daily" }] : []),
  ];
  return <>
    {rows.map(row => <p className="sp-block-aside" key={row.label}>
      <span className="sp-stat-label">{row.label}</span>{compact ? <span>{row.text}</span> : row.text}
    </p>)}
    {!compact && block.mandatory_restrictions?.length ? <div className="sp-block-aside">
      <span className="sp-stat-label">Restrictions</span>
      <ul className="sp-cues">{block.mandatory_restrictions.map(rule => <li key={rule}>{rehabRestrictionText(rule)}</li>)}</ul>
    </div> : null}
  </>;
}

/** Shared athlete view for Today, Plan and active sessions. */
export function RehabExerciseGuide({ block, demo, children }: { block: StructuredBlock; demo?: ReactNode; children?: ReactNode }) {
  const guide = getRehabExerciseGuide(block);
  const quick = getRehabQuickGuide(block, guide);
  const measured = guide.metrics.some(metric => metric.label !== "Frequency");
  const frequency = guide.metrics.find(metric => metric.label === "Frequency");
  const side = block.injury_side === "left" ? "Left side" : block.injury_side === "right" ? "Right side" : null;
  const sets = guide.metrics.find(metric => metric.label === "Sets")?.value;
  const dose = guide.metrics.filter(metric => metric.label !== "Frequency" && metric.label !== "Sets").map(metric =>
    metric.label === "Reps" ? `${metric.value} reps` : metric.label === "Hold" ? `${metric.value} hold` : metric.value);
  if (sets) dose.unshift(`${sets} ${sets === "1" ? "set" : "sets"}`);
  const load = block.resistance?.mode === "external_kg" && typeof block.resistance.kg === "number"
    ? `${block.resistance.kg} kg` : null;
  const summary = [side, ...dose, guide.selfPaced ? "Self-paced" : null, load, frequency?.value].filter(Boolean).join(" · ");
  const sources = Array.from(new Set(block.source_references ?? [])).flatMap(source => {
    try {
      const url = new URL(source);
      return url.protocol === "https:" || url.protocol === "http:" ? [url] : [];
    } catch {
      return [];
    }
  });
  const original = block.instructions?.trim() || [block.execution_instructions, ...(block.coaching_cues ?? [])].filter(Boolean).join(" ");
  return <div className="injury-sheet-body ex-detail rehab-guide sp-block-embedded">
    {summary ? <p className={measured ? "rehab-guide-dose" : "rehab-guide-pace"} aria-label="Exercise prescription">{summary}</p> : null}
    {quick.setup.length || quick.limits.length || quick.range ? <section className="rehab-guide-how" aria-label="How to perform">
      {quick.setup.length ? <p>{quick.setup.join(" ")}</p> : null}
      {quick.range || quick.limits.length ? <p>{[quick.range ? `${quick.range}.` : null, ...quick.limits].filter(Boolean).join(" ")}</p> : null}
    </section> : null}
    {quick.stop ? <p className="rehab-guide-stop"><strong>Stop if:</strong> {quick.stop}</p> : null}
    {quick.warnings.length ? <p className="rehab-guide-warning">{quick.warnings.join(" ")}</p> : null}
    {demo ? <div className="rehab-guide-demo">{demo}</div> : null}
    {original || guide.safety.length || sources.length || block.range_choice || block.resistance || block.drill_snapshot?.equipment?.length ? (
      <details className="ex-detail-section rehab-guide-details">
        <summary>Safety details</summary>
        {original ? <p>{original}</p> : null}
        <RehabPrescription block={block} compact />
        {guide.safety.length ? <RehabExerciseLimits rules={guide.safety} compact /> : null}
        {sources.length ? <ul aria-label="Sources">{sources.map(source => <li key={source.href}>
          <a href={source.href} target="_blank" rel="noopener noreferrer">{source.hostname.replace(/^www\./, "")}</a>
        </li>)}</ul> : null}
      </details>
    ) : null}
    {children}
  </div>;
}
