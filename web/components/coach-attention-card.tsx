import type { CSSProperties } from "react";

export type CoachAttentionRow = {
  initials: string;
  name: string;
  reason: string;
  /** concern: act now (red). caution: keep an eye on it (amber). */
  tone: "concern" | "caution";
  /** The severity in words, for screen readers (the dot is colour only). */
  toneLabel: string;
};

/**
 * An illustrative "Needs attention" list for the coaches page, drawn like the
 * coach workspace's own list: one row per fighter, initials, the reason in
 * plain words, and a severity dot. Static: the people are examples.
 */
export function CoachAttentionCard({
  className,
  style,
  label,
  heading,
  example,
  rows,
}: Readonly<{ className?: string; style?: CSSProperties; label: string; heading: string; example: string; rows: CoachAttentionRow[] }>) {
  return (
    <figure className={className ? `public-today-card public-attention-card ${className}` : "public-today-card public-attention-card"} style={style} aria-label={label}>
      <header className="public-today-head">
        <p className="public-today-eyebrow">{heading}</p>
        <span className="public-today-example">{example}</span>
      </header>
      <ul className="public-attention-list">
        {rows.map((row) => (
          <li key={row.name} className="public-attention-row" data-tone={row.tone}>
            <span className="public-attention-avatar" aria-hidden="true">{row.initials}</span>
            <span className="public-attention-copy">
              <span className="public-attention-name">{row.name}</span>
              <span className="public-attention-reason">{row.reason}</span>
            </span>
            <span className="public-attention-dot" aria-hidden="true" />
            <span className="sr-only">{row.toneLabel}</span>
          </li>
        ))}
      </ul>
    </figure>
  );
}
