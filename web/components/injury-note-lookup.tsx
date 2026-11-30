"use client";

import { useLayoutEffect, useRef, useState, type Ref } from "react";
import { previewInjuryNote, type InjuryNoteSuggestion } from "@/lib/api";
import { formatInjuryArea } from "@/lib/injury-display";

export function formatRecognizedInjuryArea(area: string, side: string) {
  if (!area) return "";
  return formatInjuryArea(side === "both" ? `${area} (both sides)` : [side, area].filter(Boolean).join(" "));
}

export function InjuryNoteLookup({ token, text, contextArea, onArea, onMatch, onKeep, buttonRef }: {
  token: string;
  text: string;
  contextArea?: string;
  onArea?: (area: string, match: InjuryNoteSuggestion, note: string) => void;
  onMatch?: (match: InjuryNoteSuggestion) => void;
  onKeep?: () => void;
  buttonRef?: Ref<HTMLButtonElement>;
}) {
  const requestRef = useRef<AbortController | null>(null);
  const [lookup, setLookup] = useState<{ text: string; token: string; suggestions?: InjuryNoteSuggestion[]; error?: boolean } | null>(null);
  const current = lookup?.text === text && lookup.token === token ? lookup : null;
  const loading = Boolean(current && !current.suggestions && !current.error);
  useLayoutEffect(() => () => requestRef.current?.abort(), [text, token]);

  function apply(match: InjuryNoteSuggestion, note: string) {
    onArea?.(formatRecognizedInjuryArea(match.area || match.location, match.side), match,
      note.replace(/\[[a-z_]+:[^\]]*\]/gi, "").trim());
    setLookup(null);
  }

  async function review() {
    requestRef.current?.abort();
    const controller = new AbortController();
    requestRef.current = controller;
    setLookup({ text, token });
    try {
      const suggestions = await previewInjuryNote(token, text, controller.signal, contextArea);
      if (!controller.signal.aborted && requestRef.current === controller) {
        if (onArea && suggestions.length === 1) apply(suggestions[0], text);
        else {
          if (suggestions.length === 1) onMatch?.(suggestions[0]);
          setLookup({ text, token, suggestions });
        }
      }
    } catch {
      if (!controller.signal.aborted && requestRef.current === controller) setLookup({ text, token, error: true });
    } finally {
      if (controller.signal.aborted && requestRef.current === controller) setLookup(null);
    }
  }

  return <div className="injury-note-lookup">
    <button ref={buttonRef} type="button" className="gi-notes-toggle" disabled={!text.trim() || loading}
      onClick={() => void review()}>
      {loading ? "Checking…" : onArea ? "Find matching area" : "Check what the app picked up"}
    </button>
    {current?.error && <p role="status">Could not check the text. You can keep your wording or try again.</p>}
    {current?.suggestions && (current.suggestions.length ? <ul>
      {current.suggestions.map(match => {
        const { location, side, trigger, detail, injury_type } = match;
        const typeLabel = injury_type?.replaceAll("_", " ");
        const label = formatRecognizedInjuryArea(match.area || location, side) || typeLabel || "recognised type";
        const additionalType = location && typeLabel && typeLabel !== detail.trim().toLowerCase() ? typeLabel : "";
        const summary = [label, additionalType, detail].filter((value, index, parts) =>
          value && parts.findIndex(part => part.trim().toLowerCase() === value.trim().toLowerCase()) === index);
        return <li key={`${location}:${side}:${match.injury_type ?? ""}`}>{onArea
          ? <button type="button" className="gi-notes-toggle" onClick={() => apply(match, match.detail)}>{location ? `Use ${label}` : `Use ${label} and choose area`}</button>
          : <span>{summary.join(" · ")}{trigger ? ` · Triggered by ${trigger}` : ""}</span>}</li>;
      })}
    </ul> : <p role="status">No matching body area. You can keep your wording.</p>)}
    {onKeep && (current?.error || (current?.suggestions && current.suggestions.length !== 1)) &&
      <button type="button" className="gi-notes-toggle injury-manual-entry" onClick={onKeep}>Keep my wording</button>}
  </div>;
}
