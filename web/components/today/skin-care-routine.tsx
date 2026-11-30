"use client";

import { useState } from "react";
import { useFadeThrough } from "@/components/fade-through";
import type { InjuryFlagRecord, TodayPrimarySafetyNotice } from "@/lib/types";
import { InjuryChevron, InjuryDetailSheet } from "./injury-detail-sheet";
import { getInjuryLabel } from "./today-injury-manager";

type SkinCode = Exclude<TodayPrimarySafetyNotice["code"], "head_impact_no_contact">;

/** The row's short status: what the strongest skin instruction asks for. */
const STATUS: Record<SkinCode, string> = {
  skin_care: "Daily care",
  skin_local_protection: "Protect area",
  skin_no_contact: "No contact",
  skin_medical_review: "Check first",
};

/**
 * Today's persistent Skin Care Routine: one compact row, beside rehab and
 * before training, for every active skin injury. The backend owns the
 * classification and the copy (`surface_care`, strongest first); this only
 * lists it, so a readiness decision leading the page can never hide it. Skin
 * care is not rehab: no stage, load or exposure is recorded here.
 */
export function SkinCareRoutine({ care, note, injuries }: {
  care: TodayPrimarySafetyNotice[] | undefined;
  note: string | undefined;
  injuries: InjuryFlagRecord[];
}) {
  const [open, setOpen] = useState(false);
  const fadeThrough = useFadeThrough();
  const items = (care ?? []).filter((item): item is TodayPrimarySafetyNotice & { code: SkinCode } =>
    item.code in STATUS);
  if (!items.length) return null;
  const labelOf = (id: string) => {
    const injury = injuries.find(row => row.id === id);
    return injury ? getInjuryLabel(injury) : "Skin injury";
  };
  const area = items.length === 1 ? labelOf(items[0].injury_id) : `${items.length} skin injuries`;
  const status = STATUS[items[0].code];
  return <section className="ex-row skin-care-routine" aria-label="Skin Care Routine" data-open="false">
    <div className="ex-row-head">
      <SkinCareIcon />
      <div className="ex-row-text">
        <button type="button" className="ex-row-toggle" aria-haspopup="dialog" aria-expanded={open}
          onClick={() => fadeThrough(() => setOpen(true))}>
          <span className="ex-row-title">Skin Care Routine</span>
        </button>
        <span className="ex-row-meta">{area} · {status}</span>
      </div>
      <InjuryChevron />
    </div>
    {open ? <InjuryDetailSheet title="Skin Care Routine" variant="screen" closeLabel="Back to Today"
      onClose={() => fadeThrough(() => setOpen(false))}>
      <div className="today-preview-screen skin-care-screen">
        {items.map(item => <section key={item.injury_id || item.code}>
          <p className="today-preview-meta"><span>{labelOf(item.injury_id)}</span><span>{STATUS[item.code]}</span></p>
          <h2>{item.title}</h2>
          <p>{item.action}</p>
          {item.detail ? <p className="muted">{item.detail}</p> : null}
        </section>)}
        {note ? <section>
          <p className="today-preview-meta"><span>Precautions</span></p>
          <p className="muted">{note}</p>
        </section> : null}
      </div>
    </InjuryDetailSheet> : null}
  </section>;
}

/* Lucide 0.468.0 "bandage", ISC License (see injury-type-icon.tsx). */
function SkinCareIcon() {
  return <svg className="skin-care-routine-icon" aria-hidden="true" focusable="false" viewBox="0 0 24 24"
    fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round">
    <path d="M10 10.01h.01" /><path d="M10 14.01h.01" /><path d="M14 10.01h.01" /><path d="M14 14.01h.01" />
    <path d="M18 6v12" /><path d="M6 6v12" /><rect x="2" y="6" width="20" height="12" rx="2" />
  </svg>;
}
