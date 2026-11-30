import type { ReactNode } from "react";
import { normalizeInjuryLabel } from "@/lib/injury-display";
import { writeInjuryImpact } from "@/lib/injury-impact";
import {
  readTodayOtherInjuryType, recognizedTodayInjuryType, TODAY_INJURY_TYPE_OPTIONS, TODAY_OTHER_INJURY_TYPES,
  type TodayInjuryType, type TodayOtherInjuryType,
} from "@/lib/today-injury-input";

type DisplayOnlyInjuryType = "infection" | "hernia" | "post_surgery";
export type InjuryIconType = TodayInjuryType | TodayOtherInjuryType | DisplayOnlyInjuryType;

/* Lucide 0.468.0
ISC License

Copyright (c) for portions of Lucide are held by Cole Bemis 2013-2022 as part of Feather (MIT). All other copyright (c) for Lucide are held by Lucide Contributors 2022.

Permission to use, copy, modify, and/or distribute this software for any
purpose with or without fee is hereby granted, provided that the above
copyright notice and this permission notice appear in all copies.

THE SOFTWARE IS PROVIDED "AS IS" AND THE AUTHOR DISCLAIMS ALL WARRANTIES
WITH REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF
MERCHANTABILITY AND FITNESS. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR
ANY SPECIAL, DIRECT, INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES
WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS, WHETHER IN AN
ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION, ARISING OUT OF
OR IN CONNECTION WITH THE USE OR PERFORMANCE OF THIS SOFTWARE.
*/
const icons = {
  soreness: { name: "activity", shape: <><path d="M22 12h-2.48a2 2 0 0 0-1.93 1.46l-2.35 8.36a.25.25 0 0 1-.48 0L9.24 2.18a.25.25 0 0 0-.48 0l-2.35 8.36A2 2 0 0 1 4.49 12H2" /></> },
  tightness: { name: "arrow-left-right", shape: <><path d="M8 3 4 7l4 4" /><path d="M4 7h16" /><path d="m16 21 4-4-4-4" /><path d="M20 17H4" /></> },
  bruise: { name: "circle-dot", shape: <><circle cx="12" cy="12" r="10" /><circle cx="12" cy="12" r="1" /></> },
  sprain: { name: "rotate-ccw", shape: <><path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8" /><path d="M3 3v5h5" /></> },
  strain: { name: "zap", shape: <><path d="M4 14a1 1 0 0 1-.78-1.63l9.9-10.2a.5.5 0 0 1 .86.46l-1.92 6.02A1 1 0 0 0 13 10h7a1 1 0 0 1 .78 1.63l-9.9 10.2a.5.5 0 0 1-.86-.46l1.92-6.02A1 1 0 0 0 11 14z" /></> },
  swelling: { name: "expand", shape: <><path d="m21 21-6-6m6 6v-4.8m0 4.8h-4.8" /><path d="M3 16.2V21m0 0h4.8M3 21l6-6" /><path d="M21 7.8V3m0 0h-4.8M21 3l-6 6" /><path d="M3 7.8V3m0 0h4.8M3 3l6 6" /></> },
  stiffness: { name: "lock", shape: <><rect width="18" height="11" x="3" y="11" rx="2" ry="2" /><path d="M7 11V7a5 5 0 0 1 10 0v4" /></> },
  instability: { name: "move", shape: <><path d="M12 2v20" /><path d="m15 19-3 3-3-3" /><path d="m19 9 3 3-3 3" /><path d="M2 12h20" /><path d="m5 9-3 3 3 3" /><path d="m9 5 3-3 3 3" /></> },
  hyperextension: { name: "move-horizontal", shape: <><path d="m18 8 4 4-4 4" /><path d="M2 12h20" /><path d="m6 8-4 4 4 4" /></> },
  impingement: { name: "minimize-2", shape: <><polyline points="4 14 10 14 10 20" /><polyline points="20 10 14 10 14 4" /><line x1="14" x2="21" y1="10" y2="3" /><line x1="3" x2="10" y1="21" y2="14" /></> },
  tendonitis: { name: "waypoints", shape: <><circle cx="12" cy="4.5" r="2.5" /><path d="m10.2 6.3-3.9 3.9" /><circle cx="4.5" cy="12" r="2.5" /><path d="M7 12h10" /><circle cx="19.5" cy="12" r="2.5" /><path d="m13.8 17.7 3.9-3.9" /><circle cx="12" cy="19.5" r="2.5" /></> },
  dislocation: { name: "unlink", shape: <><path d="m18.84 12.25 1.72-1.71h-.02a5.004 5.004 0 0 0-.12-7.07 5.006 5.006 0 0 0-6.95 0l-1.72 1.71" /><path d="m5.17 11.75-1.71 1.71a5.004 5.004 0 0 0 .12 7.07 5.006 5.006 0 0 0 6.95 0l1.71-1.71" /><line x1="8" x2="8" y1="2" y2="5" /><line x1="2" x2="5" y1="8" y2="8" /><line x1="16" x2="16" y1="19" y2="22" /><line x1="19" x2="22" y1="16" y2="16" /></> },
  fracture: { name: "bone", shape: <><path d="M17 10c.7-.7 1.69 0 2.5 0a2.5 2.5 0 1 0 0-5 .5.5 0 0 1-.5-.5 2.5 2.5 0 1 0-5 0c0 .81.7 1.8 0 2.5l-7 7c-.7.7-1.69 0-2.5 0a2.5 2.5 0 0 0 0 5c.28 0 .5.22.5.5a2.5 2.5 0 1 0 5 0c0-.81-.7-1.8 0-2.5Z" /></> },
  concussion: { name: "brain", shape: <><path d="M12 5a3 3 0 1 0-5.997.125 4 4 0 0 0-2.526 5.77 4 4 0 0 0 .556 6.588A4 4 0 1 0 12 18Z" /><path d="M12 5a3 3 0 1 1 5.997.125 4 4 0 0 1 2.526 5.77 4 4 0 0 1-.556 6.588A4 4 0 1 1 12 18Z" /><path d="M15 13a4.5 4.5 0 0 1-3-4 4.5 4.5 0 0 1-3 4" /><path d="M17.599 6.5a3 3 0 0 0 .399-1.375" /><path d="M6.003 5.125A3 3 0 0 0 6.401 6.5" /><path d="M3.477 10.896a4 4 0 0 1 .585-.396" /><path d="M19.938 10.5a4 4 0 0 1 .585.396" /><path d="M6 18a4 4 0 0 1-1.967-.516" /><path d="M19.967 17.484A4 4 0 0 1 18 18" /></> },
  nerve: { name: "waves", shape: <><path d="M2 6c.6.5 1.2 1 2.5 1C7 7 7 5 9.5 5c2.6 0 2.4 2 5 2 2.5 0 2.5-2 5-2 1.3 0 1.9.5 2.5 1" /><path d="M2 12c.6.5 1.2 1 2.5 1 2.5 0 2.5-2 5-2 2.6 0 2.4 2 5 2 2.5 0 2.5-2 5-2 1.3 0 1.9.5 2.5 1" /><path d="M2 18c.6.5 1.2 1 2.5 1 2.5 0 2.5-2 5-2 2.6 0 2.4 2 5 2 2.5 0 2.5-2 5-2 1.3 0 1.9.5 2.5 1" /></> },
  cut: { name: "minus", shape: <><path d="M5 12h14" /></> },
  laceration: { name: "scissors", shape: <><circle cx="6" cy="6" r="3" /><path d="M8.12 8.12 12 12" /><path d="M20 4 8.12 15.88" /><circle cx="6" cy="18" r="3" /><path d="M14.8 14.8 20 20" /></> },
  abrasion: { name: "grip", shape: <><circle cx="12" cy="5" r="1" /><circle cx="19" cy="5" r="1" /><circle cx="5" cy="5" r="1" /><circle cx="12" cy="12" r="1" /><circle cx="19" cy="12" r="1" /><circle cx="5" cy="12" r="1" /><circle cx="12" cy="19" r="1" /><circle cx="19" cy="19" r="1" /><circle cx="5" cy="19" r="1" /></> },
  blister: { name: "circle", shape: <><circle cx="12" cy="12" r="10" fill="currentColor" /></> },
  infection: { name: "infection", shape: <><circle cx="12" cy="12" r="5" /><path d="M12 2v5m0 10v5M2 12h5m10 0h5M5 5l3.5 3.5m7 7L19 19M5 19l3.5-3.5m7-7L19 5" /><circle cx="12" cy="12" r="1" /></> },
  hernia: { name: "hernia", shape: <><path d="M5 5v14m14-14v14M5 12h3a4 4 0 0 1 8 0h3" /><path d="M9 19h6" /></> },
  post_surgery: { name: "post-surgery", shape: <><path d="M3 12h18M6 8v8m6-8v8m6-8v8" /></> },
  other: { name: "ellipsis", shape: <><circle cx="12" cy="12" r="1" /><circle cx="19" cy="12" r="1" /><circle cx="5" cy="12" r="1" /></> },
} satisfies Record<Exclude<InjuryIconType, "pain" | "ligament_tear" | "tendon_rupture" | "muscle_rupture">, { name: string; shape: ReactNode }>;

export function InjuryTypeIcon({ type }: { type: InjuryIconType }) {
  const { name, shape } = icons[type === "pain" ? "soreness" : type === "muscle_rupture" ? "strain"
    : type === "ligament_tear" || type === "tendon_rupture" ? "dislocation" : type];
  return <svg className="today-injury-type-icon" data-icon={name} aria-hidden="true" focusable="false"
    viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
    {shape}
  </svg>;
}

// Resolve the icon for legacy display labels without changing the stored type.
export function displayedInjuryType(injury: { display_injury_type?: string | null; description?: string | null },
  label: string, detail: string): InjuryIconType {
  const canonical = injury.display_injury_type;
  if (canonical === "infection" || canonical === "hernia" || canonical === "post_surgery") return canonical;
  const recognized = recognizedTodayInjuryType(canonical);
  if (recognized && TODAY_OTHER_INJURY_TYPES[recognized as TodayOtherInjuryType]?.serious) return recognized;

  const description = writeInjuryImpact(injury.description ?? "", "");
  const specific = readTodayOtherInjuryType(description);
  if (specific) return specific;
  const firstSegment = description.split(". ", 1)[0].trim().toLowerCase();
  if (firstSegment === "soreness" || firstSegment === "tightness" || firstSegment === "bruise") return firstSegment;

  if (recognized) return recognized;
  if (canonical === null) return "other";
  const labels = [label, detail].map(value => normalizeInjuryLabel(value).toLowerCase());
  const matches = (word: string) => labels.some(value => value === word || value.endsWith(` ${word}`));
  const subtype = (Object.keys(TODAY_OTHER_INJURY_TYPES) as TodayOtherInjuryType[]).find(type =>
    matches(type) || matches(TODAY_OTHER_INJURY_TYPES[type].word) || matches(TODAY_OTHER_INJURY_TYPES[type].label.toLowerCase()));
  return subtype ?? TODAY_INJURY_TYPE_OPTIONS.find(option => option.value !== "other" && matches(option.value))?.value
    ?? (detail === "Cut / laceration" ? "cut" : "other");
}
