"use client";

import { useEffect, useRef, useState } from "react";
import { previewInjuryNote, type InjuryNoteSuggestion } from "@/lib/api";

export function injuryNoteAreaLabel(location: string, side: string) {
  return side === "both" ? `${location} (both sides)` : [side, location].filter(Boolean).join(" ");
}

export function InjuryNoteLookup({ token, text, onArea }: {
  token: string;
  text: string;
  onArea?: (area: string) => void;
}) {
  const requestRef = useRef<AbortController | null>(null);
  const [lookup, setLookup] = useState<{ text: string; suggestions?: InjuryNoteSuggestion[]; error?: boolean } | null>(null);
  const current = lookup?.text === text ? lookup : null;
  const loading = Boolean(current && !current.suggestions && !current.error);
  useEffect(() => () => requestRef.current?.abort(), [text, token]);

  async function review() {
    requestRef.current?.abort();
    const controller = new AbortController();
    requestRef.current = controller;
    setLookup({ text });
    try {
      const suggestions = await previewInjuryNote(token, text, controller.signal);
      if (!controller.signal.aborted) setLookup({ text, suggestions });
    } catch {
      if (!controller.signal.aborted) setLookup({ text, error: true });
    } finally {
      if (controller.signal.aborted && requestRef.current === controller) setLookup(null);
    }
  }

  return <div className="injury-note-lookup">
    <button type="button" className="gi-notes-toggle" disabled={!text.trim() || loading}
      onClick={() => void review()}>
      {loading ? "Checking…" : onArea ? "Find matching area" : "Check what the app picked up"}
    </button>
    {current?.error && <p role="status">Could not check the text. You can keep your wording or try again.</p>}
    {current?.suggestions && (current.suggestions.length ? <ul>
      {current.suggestions.map(({ location, side, trigger, detail }) => {
        const label = injuryNoteAreaLabel(location, side);
        return <li key={label}>{onArea
          ? <button type="button" className="gi-notes-toggle" onClick={() => onArea(label)}>Use {label}</button>
          : <span>{label} · {detail}{trigger ? ` · Triggered by ${trigger}` : ""}</span>}</li>;
      })}
    </ul> : <p role="status">No matching body area. You can keep your wording.</p>)}
  </div>;
}
