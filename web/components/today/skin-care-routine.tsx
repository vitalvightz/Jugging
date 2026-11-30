"use client";

import { useState } from "react";
import { RegionThumbnail } from "@/components/body-map";
import { useFadeThrough } from "@/components/fade-through";
import type { InjuryFlagRecord, TodaySurfaceCareRoutine } from "@/lib/types";
import { InjuryChevron, InjuryDetailSheet } from "./injury-detail-sheet";

/**
 * Today's persistent Skin Care Routine: one compact row, beside rehab and
 * before training, for every active skin injury. The backend builds the whole
 * routine (`surface_care`) from each injury's taxonomy surface type and surface
 * class, using the reviewed wound guidance; this only lays it out. No readiness
 * decision can hide it. Skin care is not rehab: no stage, load or exposure.
 */
export function SkinCareRoutine({ care, injuries }: {
  care: TodaySurfaceCareRoutine | null | undefined;
  injuries: InjuryFlagRecord[];
}) {
  const [open, setOpen] = useState(false);
  const fadeThrough = useFadeThrough();
  const items = care?.items ?? [];
  if (!care || !items.length) return null;
  const area = items.length === 1 ? items[0].label : `${items.length} skin injuries`;
  return <section className="ex-row skin-care-routine" aria-label="Skin Care Routine" data-open="false">
    <div className="ex-row-head">
      <SkinIcon name="cover" className="skin-care-routine-icon" />
      <div className="ex-row-text">
        <button type="button" className="ex-row-toggle" aria-haspopup="dialog" aria-expanded={open}
          onClick={() => fadeThrough(() => setOpen(true))}>
          <span className="ex-row-title">Skin Care Routine</span>
        </button>
        <span className="ex-row-meta">{area} · {care.status}</span>
      </div>
      <InjuryChevron />
    </div>
    {open ? <InjuryDetailSheet title="Skin Care Routine" variant="screen" closeLabel="Back to Today"
      onClose={() => fadeThrough(() => setOpen(false))}>
      <div className="today-preview-screen skin-care-screen">
        <p className="today-preview-meta"><span>{area} · {care.status}</span></p>
        <ul className="skin-care-steps" aria-label="Daily care">
          {care.daily_care.map(step => <li key={step.key}>
            <SkinIcon name={step.key} /><strong>{step.label}</strong><span>{step.text}</span>
          </li>)}
        </ul>
        <section aria-labelledby="skin-care-injuries">
          <h2 id="skin-care-injuries" className="today-preview-meta">Your injuries</h2>
          <ul className="skin-care-injuries">
            {items.map(item => {
              const injury = injuries.find(row => row.id === item.injury_id);
              return <li key={item.injury_id || item.label}>
                <span className="skin-care-thumb" aria-hidden="true">{injury
                  ? <RegionThumbnail area={injury.body_area} location={injury.canonical_location ?? injury.body_region} laterality={injury.side} />
                  : <SkinIcon name="cover" />}</span>
                <span className="skin-care-injury-text">
                  <strong>{item.label}</strong>
                  <small>{item.status}</small>
                  {item.instruction ? <span>{item.instruction}</span> : null}
                  <span>{item.stop_rule}</span>
                </span>
              </li>;
            })}
          </ul>
        </section>
        <section aria-labelledby="skin-care-training">
          <h2 id="skin-care-training" className="today-preview-meta">Training precautions</h2>
          <p className="skin-care-lead"><SkinIcon name="protect" />{care.training_precaution}</p>
          <p className="muted">{care.contact_rule}</p>
        </section>
        <section aria-labelledby="skin-care-watch">
          <h2 id="skin-care-watch" className="today-preview-meta">Watch for</h2>
          <ul className="skin-care-watch">
            {care.watch_for.map((sign, index) => <li key={sign}><SkinIcon name={WATCH_ICONS[index % WATCH_ICONS.length]} />{sign}</li>)}
          </ul>
        </section>
        <section className="skin-care-help" role="note" aria-labelledby="skin-care-help">
          <h2 id="skin-care-help">Get it checked</h2>
          {care.get_help.map(line => <p key={line}>{line}</p>)}
          <p className="skin-care-urgent">{care.urgent_help}</p>
        </section>
      </div>
    </InjuryDetailSheet> : null}
  </section>;
}

const WATCH_ICONS = ["spread", "swelling", "clean", "zap"] as const;

/* Lucide 0.468.0 (bandage, droplet, shield-check, waves, circle-dot, zap), ISC License (see injury-type-icon.tsx). */
const SHAPES = {
  cover: <><path d="M10 10.01h.01" /><path d="M10 14.01h.01" /><path d="M14 10.01h.01" /><path d="M14 14.01h.01" /><path d="M18 6v12" /><path d="M6 6v12" /><rect x="2" y="6" width="20" height="12" rx="2" /></>,
  clean: <path d="M12 22a7 7 0 0 0 7-7c0-2-1-3.9-3-5.5s-3.5-4-4-6.5c-.5 2.5-2 4.9-4 6.5C6 11.1 5 13 5 15a7 7 0 0 0 7 7z" />,
  protect: <><path d="M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1z" /><path d="m9 12 2 2 4-4" /></>,
  spread: <><path d="M2 6c.6.5 1.2 1 2.5 1C7 7 7 5 9.5 5c2.6 0 2.4 2 5 2 2.5 0 2.5-2 5-2 1.3 0 1.9.5 2.5 1" /><path d="M2 12c.6.5 1.2 1 2.5 1 2.5 0 2.5-2 5-2 2.6 0 2.4 2 5 2 2.5 0 2.5-2 5-2 1.3 0 1.9.5 2.5 1" /><path d="M2 18c.6.5 1.2 1 2.5 1 2.5 0 2.5-2 5-2 2.6 0 2.4 2 5 2 2.5 0 2.5-2 5-2 1.3 0 1.9.5 2.5 1" /></>,
  swelling: <><circle cx="12" cy="12" r="10" /><circle cx="12" cy="12" r="4" /></>,
  zap: <path d="M4 14a1 1 0 0 1-.78-1.63l9.9-10.2a.5.5 0 0 1 .86.46l-1.92 6.02A1 1 0 0 0 13 10h7a1 1 0 0 1 .78 1.63l-9.9 10.2a.5.5 0 0 1-.86-.46l1.92-6.02A1 1 0 0 0 11 14z" />,
};

function SkinIcon({ name, className = "skin-care-icon" }: { name: keyof typeof SHAPES; className?: string }) {
  return <svg className={className} aria-hidden="true" focusable="false" viewBox="0 0 24 24"
    fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round">{SHAPES[name]}</svg>;
}
