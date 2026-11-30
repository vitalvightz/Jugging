"use client";

import { type PointerEvent, useEffect, useId, useRef, useState } from "react";

import anatomyAliases from "@/lib/body-map-aliases.generated.json";

import { profileArm, profileArmContours, profileArmPose, profileArmRegions, profileContours, profileFarLeg, profileOutline, profileRegions } from "./body-map-profile";

const views = ["front", "left", "back", "right"] as const;
export type BodyMapSide = typeof views[number];
const viewNames = { front: "Front", left: "Left", back: "Back", right: "Right" };
export type BodyMapLayer = "muscle" | "joint";
export type BodyMapSeverity = "low" | "moderate" | "high";

export type BodyMapSelection = {
  // Stable zone key (e.g. "l_shoulder") used to keep the zone lit even after the
  // athlete edits the free-text area. Optional so legacy/manually-typed injuries
  // still match by label.
  zone?: string;
  label: string;
  location?: string;
  laterality?: string | null;
  active?: boolean;
  severity?: BodyMapSeverity | "";
};

type Zone = {
  label: string;
  cx: number;
  cy: number;
  // Tap/hit radius. Muscles draw at their rx/ry instead; joints draw a small
  // precise point but keep this full radius as an invisible hit circle so
  // phone tap targets stay large.
  r: number;
  // Which anatomy layer the zone belongs to. "muscle" zones show on the
  // Muscles layer, "joint" zones on the Joints & bones layer, and "both"
  // zones (head, shoulders, shins, spine) on either. A marked zone is always
  // rendered regardless of the active layer so a selection can never vanish
  // behind the toggle.
  layer: "muscle" | "joint" | "both";
  // Soft-ellipse dimensions used when the zone renders muscle-style. `rot`
  // tilts the ellipse (degrees, clockwise) so arm muscles follow the limb.
  rx?: number;
  ry?: number;
  rot?: number;
};

// Anatomical "Left"/"Right" refer to the figure's own side. Screen position must
// differ per view because the two views are not mirror images of each other:
//
//   * FRONT view faces the athlete, so it reads like a mirror — the athlete's
//     left side appears on the viewer's right (higher cx) and vice versa. So
//     "Left" zones render at higher cx, "Right" zones at lower cx.
//   * BACK view looks at the athlete from behind, so screen and anatomy line up —
//     the athlete's left is on the viewer's left (lower cx). So "Left" zones
//     render at lower cx, "Right" zones at higher cx (see BACK_ZONES below).
//
// This keeps "tap the side you feel it on" intuitive while the label stays
// anatomically correct on both views.
//
// Zone labels double as the injury's free-text area, so every label must be a
// phrase the shared injury location vocabulary (fightcamp LOCATION_MAP)
// resolves — bicep, forearm, groin, ribs, hand, foot, traps, tricep, Achilles
// are all known locations.
const FRONT_ZONES: Record<string, Zone> = {
  head: { label: "Head / Neck", cx: 90, cy: 21, r: 17, layer: "both", rx: 13, ry: 16 },
  l_shoulder: { label: "Left shoulder", cx: 124, cy: 68, r: 13, layer: "both", rx: 11, ry: 9, rot: 20 },
  r_shoulder: { label: "Right shoulder", cx: 56, cy: 68, r: 13, layer: "both", rx: 11, ry: 9, rot: -20 },
  chest: { label: "Chest", cx: 90, cy: 88, r: 14, layer: "muscle", rx: 20, ry: 11 },
  l_bicep: { label: "Left bicep", cx: 133, cy: 94, r: 10, layer: "muscle", rx: 6.5, ry: 12, rot: -19 },
  r_bicep: { label: "Right bicep", cx: 47, cy: 94, r: 10, layer: "muscle", rx: 6.5, ry: 12, rot: 19 },
  ribs: { label: "Ribs", cx: 90, cy: 106, r: 11, layer: "joint" },
  l_elbow: { label: "Left elbow", cx: 141, cy: 118, r: 10, layer: "joint" },
  r_elbow: { label: "Right elbow", cx: 39, cy: 118, r: 10, layer: "joint" },
  core: { label: "Core", cx: 90, cy: 122, r: 14, layer: "muscle", rx: 13, ry: 15 },
  l_forearm: { label: "Left forearm", cx: 146, cy: 137, r: 9, layer: "muscle", rx: 6, ry: 12, rot: -15 },
  r_forearm: { label: "Right forearm", cx: 34, cy: 137, r: 9, layer: "muscle", rx: 6, ry: 12, rot: 15 },
  l_wrist: { label: "Left wrist", cx: 151, cy: 156, r: 9, layer: "joint" },
  r_wrist: { label: "Right wrist", cx: 29, cy: 156, r: 9, layer: "joint" },
  l_hip: { label: "Left hip", cx: 110, cy: 155, r: 12, layer: "joint" },
  r_hip: { label: "Right hip", cx: 70, cy: 155, r: 12, layer: "joint" },
  groin: { label: "Groin", cx: 90, cy: 168, r: 9, layer: "muscle", rx: 10, ry: 7 },
  l_hand: { label: "Left hand", cx: 159, cy: 181, r: 9, layer: "joint" },
  r_hand: { label: "Right hand", cx: 21, cy: 181, r: 9, layer: "joint" },
  l_quad: { label: "Left quad", cx: 105, cy: 190, r: 12, layer: "muscle", rx: 9, ry: 17 },
  r_quad: { label: "Right quad", cx: 75, cy: 190, r: 12, layer: "muscle", rx: 9, ry: 17 },
  l_knee: { label: "Left knee", cx: 105, cy: 220, r: 10, layer: "joint" },
  r_knee: { label: "Right knee", cx: 75, cy: 220, r: 10, layer: "joint" },
  l_shin: { label: "Left shin", cx: 105, cy: 252, r: 10, layer: "both", rx: 6, ry: 16 },
  r_shin: { label: "Right shin", cx: 75, cy: 252, r: 10, layer: "both", rx: 6, ry: 16 },
  l_ankle: { label: "Left ankle", cx: 105, cy: 282, r: 9, layer: "joint" },
  r_ankle: { label: "Right ankle", cx: 75, cy: 282, r: 9, layer: "joint" },
  l_foot: { label: "Left foot", cx: 114, cy: 300, r: 9, layer: "joint" },
  r_foot: { label: "Right foot", cx: 66, cy: 300, r: 9, layer: "joint" },
};

// Back view is NOT a mirror: the athlete's left sits on the viewer's left. So
// every "Left" zone takes the lower cx and every "Right" zone the higher cx —
// the opposite of FRONT_ZONES — while the anatomical labels stay the same.
const BACK_ZONES: Record<string, Zone> = {
  head: { label: "Head / Neck", cx: 90, cy: 21, r: 17, layer: "both", rx: 13, ry: 16 },
  traps: { label: "Traps", cx: 90, cy: 58, r: 9, layer: "muscle", rx: 13, ry: 6.5 },
  l_shoulder: { label: "Left shoulder", cx: 56, cy: 68, r: 13, layer: "both", rx: 11, ry: 9, rot: -20 },
  r_shoulder: { label: "Right shoulder", cx: 124, cy: 68, r: 13, layer: "both", rx: 11, ry: 9, rot: 20 },
  upper_back: { label: "Upper back", cx: 90, cy: 90, r: 13, layer: "both", rx: 15, ry: 12 },
  l_tricep: { label: "Left tricep", cx: 47, cy: 94, r: 10, layer: "muscle", rx: 6.5, ry: 12, rot: 19 },
  r_tricep: { label: "Right tricep", cx: 133, cy: 94, r: 10, layer: "muscle", rx: 6.5, ry: 12, rot: -19 },
  l_elbow: { label: "Left elbow", cx: 39, cy: 118, r: 10, layer: "joint" },
  r_elbow: { label: "Right elbow", cx: 141, cy: 118, r: 10, layer: "joint" },
  lower_back: { label: "Lower back", cx: 90, cy: 126, r: 14, layer: "both", rx: 12, ry: 10 },
  l_forearm: { label: "Left forearm", cx: 34, cy: 137, r: 9, layer: "muscle", rx: 6, ry: 12, rot: 15 },
  r_forearm: { label: "Right forearm", cx: 146, cy: 137, r: 9, layer: "muscle", rx: 6, ry: 12, rot: -15 },
  l_wrist: { label: "Left wrist", cx: 29, cy: 156, r: 9, layer: "joint" },
  r_wrist: { label: "Right wrist", cx: 151, cy: 156, r: 9, layer: "joint" },
  l_hip: { label: "Left hip", cx: 70, cy: 150, r: 11, layer: "joint" },
  r_hip: { label: "Right hip", cx: 110, cy: 150, r: 11, layer: "joint" },
  l_glute: { label: "Left glute", cx: 70, cy: 158, r: 12, layer: "muscle", rx: 9.5, ry: 8 },
  r_glute: { label: "Right glute", cx: 110, cy: 158, r: 12, layer: "muscle", rx: 9.5, ry: 8 },
  l_hand: { label: "Left hand", cx: 21, cy: 181, r: 9, layer: "joint" },
  r_hand: { label: "Right hand", cx: 159, cy: 181, r: 9, layer: "joint" },
  l_ham: { label: "Left hamstring", cx: 75, cy: 190, r: 12, layer: "muscle", rx: 9, ry: 16 },
  r_ham: { label: "Right hamstring", cx: 105, cy: 190, r: 12, layer: "muscle", rx: 9, ry: 16 },
  l_knee: { label: "Left knee", cx: 75, cy: 220, r: 10, layer: "joint" },
  r_knee: { label: "Right knee", cx: 105, cy: 220, r: 10, layer: "joint" },
  l_calf: { label: "Left calf", cx: 75, cy: 252, r: 10, layer: "muscle", rx: 6.5, ry: 14 },
  r_calf: { label: "Right calf", cx: 105, cy: 252, r: 10, layer: "muscle", rx: 6.5, ry: 14 },
  l_achilles: { label: "Left Achilles", cx: 75, cy: 264, r: 8, layer: "joint" },
  r_achilles: { label: "Right Achilles", cx: 105, cy: 264, r: 8, layer: "joint" },
  l_ankle: { label: "Left ankle", cx: 75, cy: 283, r: 9, layer: "joint" },
  r_ankle: { label: "Right ankle", cx: 105, cy: 283, r: 9, layer: "joint" },
};

// Half of the body outline (the viewer-left side, x < 90). The full figure is
// this path plus a mirrored <use> across the vertical centre line x=90, which
// guarantees the silhouette stays symmetric. The path is deliberately left
// open: the fill auto-closes it straight up the centre line (so the torso
// fills solid) while the stroke skips that closing edge, avoiding a visible
// seam down the middle of the figure.
const SILHOUETTE_HALF = [
  "M90 34 L84 35",
  "C83.6 40 83 44 79 47",
  "C67 49 55 54 50.5 63",
  "C44 69 42 77 41.5 85",
  "C39 93 40 106 36 117",
  "C30 123 30 131 30 138",
  "C29.5 146 27.5 152 25.5 159",
  "C23.5 166 21.5 172 20.5 178",
  "C19.5 184 20.5 190 23.5 191",
  "C26.5 192 28.5 188 29.5 183",
  "C31 179 33 176 34 172 Q35 168 33 168 L34 163",
  "C36 155 38 147 40 139",
  "C42 131 44 124 46 117",
  "C48 108 50 98 52.5 90",
  "C53.5 86 55 83 57 81",
  "C58 92 60 103 63 112",
  "C66 122 68 130 65 139",
  "C63.5 144 61.5 150 60.5 157",
  "C59.5 166 60.5 174 62.5 182",
  "C61.5 194 66 204 67 214",
  "C66.5 222 65.5 229 66.5 236",
  "C62.5 245 66 257 69 267",
  "C69.5 274 69.5 281 70.5 287",
  "C70.5 293 68.5 297 64.5 300",
  "C61 303 61 307 65 308",
  "L80 308",
  "C83 307 84 302 84 297",
  "C83.5 288 82.5 278 82.5 268",
  "C81.5 257 82.5 246 83.5 237",
  "C84.5 229 84.5 222 85.5 214",
  "C86.5 203 87.5 193 88.5 184",
  "C89.5 178 90 174 90 171",
].join(" ");

function findSelectionForZone(
  selections: BodyMapSelection[],
  zoneKey: string,
): BodyMapSelection | undefined {
  // Prefer the stable zone key so the zone stays lit even after the athlete
  // rewrites the free-text area. Fall back to a label match for legacy or
  // manually-typed injuries that have no zone key yet.
  const byZone = selections.find((entry) => entry.zone && entry.zone === zoneKey);
  if (byZone) {
    return byZone;
  }
  return selections.find(entry => !entry.zone &&
    bodyMapSectionCandidates(entry.label, entry.location, entry.laterality).includes(zoneKey));
}

// Original contours use the viewer-left half of the existing 180 × 316 figure.
const headOutline = "M77 17C77 9 82 4 90 4C98 4 103 9 103 17L102 24C101 29 98 34 94 36Q90 39 86 36C82 34 79 29 78 24Z";

const contours: Record<string, string> = {
  head: headOutline + " M85 36Q90 40 95 36L99 46Q90 51 81 46Z",
  shoulder: "M46 73C47 63 53 56 63 54Q64 60 61 65C58 72 54 77 50 83Q46 81 46 73Z",
  bicep: "M51 79Q55 82 52 92C50 100 47 105 42 111Q40 103 43 94Q46 84 51 79Z",
  tricep: "M48 80Q53 76 54 83C54 91 48 100 44 111Q40 108 41 99C42 92 45 86 48 80Z",
  elbow: "M38 112Q43 109 46 114L43 122Q38 126 36 120Z",
  forearm: "M37 123Q40 120 43 124C43 131 39 140 31 152L29 154Q30 145 31 137Q32 129 37 123Z",
  wrist: "M26 154L35 156L33 163L24 161Z",
  hand: "M24 164L33 166L30 179L27 183L25 190Q20 194 20 186L21 176Z",
  chest: "M60 69C69 63 79 61 88 66L88 87Q84 94 76 93Q65 92 61 83Z M120 69C111 63 101 61 92 66L92 87Q96 94 104 93Q115 92 119 83Z",
  ribs: "M63 91Q72 98 85 97L84 101Q71 102 64 96Z M65 100Q74 106 83 105L82 109Q74 110 67 105Z M117 91Q108 98 95 97L96 101Q109 102 116 96Z M115 100Q106 106 97 105L98 109Q106 110 113 105Z",
  core: "M77 103Q83 105 89 103V117H78Z M91 103Q97 105 103 103L102 117H91Z M79 120H89V138Q82 135 79 128Z M91 120H101Q100 133 91 138Z",
  traps: "M82 45Q90 49 98 45Q101 53 114 57Q103 62 90 78Q78 62 66 57Q79 52 82 45Z",
  upper_back: "M61 69Q73 66 86 81Q88 95 87 113C77 107 71 99 66 91Q61 80 61 69Z M119 69Q107 66 94 81Q92 95 93 113C103 107 109 99 114 91Q119 80 119 69Z",
  lower_back: "M69 106C74 114 81 118 88 121L89 146Q81 143 70 136Q72 124 69 106Z M111 106C106 114 99 118 92 121L91 146Q99 143 110 136Q108 124 111 106Z",
  hip: "M64 143Q69 138 77 139Q76 148 64 162Q60 156 64 143Z",
  groin: "M72 149Q81 153 89 163L87 177Q78 165 72 149Z M108 149Q99 153 91 163L93 177Q102 165 108 149Z",
  glute: "M66 146Q77 140 87 149L88 166Q79 177 65 169Q61 158 66 146Z",
  quad: "M65 169Q70 165 76 170C80 181 79 198 74 212Q66 207 65 169Z M79 170Q85 172 87 180Q86 204 79 214Q76 209 78 203Q82 184 79 170Z",
  ham: "M64 174Q72 177 77 174Q79 191 72 212Q66 199 64 174Z M80 174L87 171Q88 191 79 214Q75 204 80 174Z",
  knee: "M68 215Q74 212 81 216Q83 223 76 229Q69 227 68 220Z",
  shin: "M70 233L78 230Q80 250 73 276Q69 254 70 233Z",
  calf: "M68 233Q71 228 75 236C74 247 72 252 74 262Q66 259 67 246Q66 239 68 233Z M76 235Q80 228 82 235Q85 249 77 264Q73 263 75 255Q77 246 76 235Z",
  achilles: "M72 260Q76 264 79 259L77 282L73 285Z",
  ankle: "M70 277Q74 280 80 276L82 285Q78 292 70 288Z",
  foot: "M71 290L81 290L83 302Q82 308 76 307H65Q60 305 66 299Z",
};

function Region({ name, zone, className }: { name: string; zone: Zone; className: string }) {
  return <path className={className} d={contours[name.replace(/^[lr]_/, "")]}
    transform={zone.cx > 90 ? "translate(180 0) scale(-1 1)" : undefined} />;
}

function Figure() {
  const id = useId();
  return <>
    <defs><path id={`body-half-${id}`} d={SILHOUETTE_HALF} /></defs>
    <g className="body-map-silhouette">
      <path d={headOutline} />
      <use href={`#body-half-${id}`} />
      <use href={`#body-half-${id}`} transform="scale(-1 1) translate(-180 0)" />
    </g>
  </>;
}

// Interior landmarks use the same half-figure coordinates as the region shapes.
const anatomyLines = {
  front: [
    "M83 37Q84 46 89 52 M66 56Q78 53 88 58", // Neck and collarbone
    "M62 74Q70 77 86 72 M65 85Q75 89 85 85 M51 67Q53 63 58 59",
    "M46 92Q45 99 43 105 M36 130Q34 139 32 146 M26 174L23 185",
    "M67 96Q70 110 77 115 M80 109Q84 111 88 110 M81 126Q84 128 88 127",
    "M68 149Q81 147 88 158 M69 177Q69 194 73 202",
    "M70 221Q74 225 80 221 M75 237Q74 252 73 267",
  ],
  back: [
    "M84 38Q85 48 89 52 M69 56Q80 60 88 72",
    "M63 74Q74 74 82 86Q78 91 84 99", // Shoulder blade
    "M62 83Q70 98 84 107 M73 117Q80 127 87 135",
    "M49 85Q47 95 44 103 M39 128Q37 139 32 147 M26 174L23 185",
    "M66 158Q75 165 86 158 M68 170Q76 175 85 169",
    "M71 182Q74 196 72 205 M68 219Q75 215 82 219",
    "M70 239Q69 248 72 254 M77 266L75 280",
  ],
} satisfies Record<"front" | "back", string[]>;

function AnatomyLines({ side }: { side: "front" | "back" }) {
  const outline = anatomyLines[side].join(" ");
  return <g className="body-map-contours" aria-hidden="true">
    <path d={outline} />
    <path d={outline} transform="translate(180 0) scale(-1 1)" />
    <path d={side === "front" ? "M90 60V96 M90 104V138" : "M90 51Q88 80 90 108T90 148"} />
  </g>;
}

// Map canonical anatomy onto the sections the figure actually draws. Some
// specific areas (e.g. fingers) share a highlight while keeping their own label.
const sectionsByLocation: Record<keyof typeof anatomyAliases, string> = {
  achilles: "achilles", ankle: "ankle", biceps: "bicep", calf: "calf",
  chest: "chest", core: "core", elbow: "elbow", eye: "head", face: "head",
  fingers: "hand", foot: "foot", forearm: "forearm", glute: "glute", glutes: "glute",
  groin: "groin", hamstring: "ham", hand: "hand", head: "head", heel: "foot",
  hip: "hip", "hip flexor": "hip", jaw: "head", knee: "knee",
  "lower back": "lower_back", neck: "head", obliques: "core", quads: "quad",
  shin: "shin", shoulder: "shoulder", "si joint": "lower_back", toe: "foot",
  triceps: "tricep", "upper back": "upper_back", wrist: "wrist",
};

const sectionsByAlias = new Map<string, string>();
for (const [location, aliases] of Object.entries(anatomyAliases)) {
  const section = sectionsByLocation[location as keyof typeof anatomyAliases];
  for (const alias of aliases) sectionsByAlias.set(normalizeMapLocation(alias), section);
  sectionsByAlias.set(location, section);
}
// Keep drawn sections and landmarks more specific than the training taxonomy.
for (const [alias, section] of Object.entries({
  "head / neck": "head", rib: "ribs", ribs: "ribs", ribcage: "ribs",
  "rib cage": "ribs", traps: "traps", trapezius: "traps", sternum: "chest",
  pelvis: "hip", pelvic: "hip", coccyx: "lower_back", tailbone: "lower_back",
})) sectionsByAlias.set(alias, section);

function normalizeMapLocation(location: string) {
  return location.trim().toLowerCase().replaceAll("_", " ").replace(/\s+/g, " ");
}

const broadSections = new Map<string, string[]>([
  ["arm", ["bicep", "elbow", "forearm"]], ["upper arm", ["bicep"]],
  ["leg", ["quad", "knee", "shin"]], ["lower leg", ["shin"]], ["thigh", ["quad"]],
  ["torso", ["chest", "core"]], ["trunk", ["chest", "core"]],
  ["back", ["upper_back", "lower_back"]], ["spine", ["upper_back", "lower_back"]],
]);
for (const name of ["arm", "upper arm", "leg", "lower leg", "thigh"] as const) {
  broadSections.set(`${name}s`, broadSections.get(name)!);
}

function bodyMapSectionCandidates(area: string, location?: string | null, laterality?: string | null) {
  const normalizedArea = normalizeMapLocation(area);
  const side = normalizedArea.endsWith(" (both sides)") ? "both"
    : /^(left|right|both|bilateral) /.exec(normalizedArea)?.[1] ?? laterality;
  const unqualified = normalizedArea.replace(/^(left|right|both|bilateral) /, "").replace(/ \(both sides\)$/, "");
  const section = sectionsByAlias.get(unqualified) ?? sectionsByAlias.get(normalizeMapLocation(location ?? ""));
  const sections = section ? [section] : broadSections.get(unqualified) ?? [];
  return sections.flatMap(key => {
    if (FRONT_ZONES[key] || BACK_ZONES[key]) return [key];
    if (side === "left" || side === "right") return [`${side[0]}_${key}`];
    return [`l_${key}`, `r_${key}`];
  });
}

export function RegionThumbnail({ area, zone, location, laterality }: { area: string; zone?: string; location?: string | null; laterality?: string | null }) {
  const keys = zone && (FRONT_ZONES[zone] || BACK_ZONES[zone])
    ? [zone] : bodyMapSectionCandidates(area, location, laterality);
  for (const side of ["front", "back"] as const) {
    const zones = side === "front" ? FRONT_ZONES : BACK_ZONES;
    const matches = Object.entries(zones).filter(([key]) => keys.includes(key));
    if (!matches.length) continue;
    const centerX = matches.reduce((sum, [, region]) => sum + region.cx, 0) / matches.length;
    const shoulder = matches.some(([key]) => key.endsWith("_shoulder"));
    const x = shoulder ? (centerX + 90) / 2 : centerX;
    const heights = matches.map(([, region]) => region.cy);
    const y = (Math.min(...heights) + Math.max(...heights)) / 2 - (shoulder ? 8 : 0);
    const size = Math.max(shoulder ? 76 : 64, ...matches.map(([, region]) =>
      2 * Math.max(Math.abs(region.cx - x), Math.abs(region.cy - y)) + 34));
    return <svg className="injury-anatomy" aria-hidden="true" viewBox={`${x - size / 2} ${y - size / 2} ${size} ${size}`}>
      <Figure />
      {Object.entries(zones).filter(([, region]) => region.layer !== "joint").map(([key, region]) =>
        <Region key={key} name={key} zone={region} className="anatomy-contour" />)}
      {matches.map(([key, region]) => <Region key={key} name={key} zone={region} className="anatomy-highlight" />)}
      <AnatomyLines side={side} />
    </svg>;
  }
  return <svg className="injury-anatomy" viewBox="35 0 110 140" aria-hidden="true"><Figure /><AnatomyLines side="front" /></svg>;
}

function profileZones(side: "left" | "right") {
  const zones: Record<string, Zone> = {};
  for (const [region, [cx, cy]] of Object.entries(profileRegions)) {
    const key = region === "ribs" ? region : (side === "left" ? "l_" : "r_") + region;
    zones[key] = { ...(FRONT_ZONES[key] ?? BACK_ZONES[key]), cx, cy, rx: 5, ry: 6 };
  }
  return zones;
}

const zonesByView = { front: FRONT_ZONES, back: BACK_ZONES, left: profileZones("left"), right: profileZones("right") };

export function injuryOpeningView(area: string, location?: string | null, laterality?: string | null): BodyMapSide {
  const keys = bodyMapSectionCandidates(area, location, laterality);
  if (keys.length === 1 && /^[lr]_(hip|shoulder)$/.test(keys[0])) {
    return keys[0].startsWith("l_") ? "left" : "right";
  }
  return keys.some(key => BACK_ZONES[key] && !FRONT_ZONES[key]) ? "back" : "front";
}

const searchableRegions = Object.entries({ ...FRONT_ZONES, ...BACK_ZONES });

export function bodyMapZoneLabel(zone: string) {
  return (FRONT_ZONES[zone] ?? BACK_ZONES[zone])?.label;
}

// Resolve only an unambiguous existing zone; never guess a missing side.
export function recognizedBodyMapZone(area: string, location?: string | null, laterality?: string | null) {
  const keys = bodyMapSectionCandidates(area, location, laterality);
  return keys.length === 1 ? searchableRegions.find(([key]) => key === keys[0]) : undefined;
}

export function bodyMapLocationHasSides(location: string) {
  return bodyMapSectionCandidates(location).some(key => key.startsWith("l_"));
}

function isOneEditAway(query: string, word: string) {
  if (Math.abs(query.length - word.length) > 1) return false;
  const first = [...query].findIndex((letter, index) => letter !== word[index]);
  const index = first < 0 ? query.length : first;
  if (query.length > word.length) return query.slice(index + 1) === word.slice(index);
  if (query.length < word.length) return query.slice(index) === word.slice(index + 1);
  return query.slice(index + 1) === word.slice(index + 1)
    || (query[index] === word[index + 1] && query[index + 1] === word[index]
      && query.slice(index + 2) === word.slice(index + 2));
}

function findRegions(query: string) {
  const tokens = query.toLowerCase().match(/[a-z]+/g) ?? [];
  if (!tokens.length) return [];
  const exactKeys = bodyMapSectionCandidates(query);
  if (exactKeys.length) {
    return searchableRegions.filter(([key]) => exactKeys.includes(key))
      .map(([key, zone]) => ({ key, zone, score: 0 }));
  }
  return searchableRegions.flatMap(([key, zone]) => {
    const words = zone.label.toLowerCase().match(/[a-z]+/g) ?? [];
    const scores = tokens.map(token => Math.min(...words.map(word =>
      word === token ? 0 : word.startsWith(token) ? 1
        : token.length >= 3 && isOneEditAway(token, word) ? 2 : Infinity,
    )));
    const score = scores.reduce((sum, value) => sum + value, 0);
    return Number.isFinite(score) ? [{ key, zone, score }] : [];
  }).sort((a, b) => a.score - b.score).slice(0, 5);
}

interface BodyMapProps {
  side: BodyMapSide;
  selections: BodyMapSelection[];
  onZoneSelect: (zone: string, label: string) => void;
  onSideChange: (side: BodyMapSide) => void;
  showRegionSearch?: boolean;
}

export function isMuscleBodyMapZone(zone: string): boolean {
  return FRONT_ZONES[zone]?.layer === "muscle" || BACK_ZONES[zone]?.layer === "muscle";
}

export function BodyMap({ side, selections, onZoneSelect, onSideChange, showRegionSearch = false }: BodyMapProps) {
  const [layer, setLayer] = useState<BodyMapLayer>("muscle");
  const [regionQuery, setRegionQuery] = useState("");
  const matches = findRegions(regionQuery);
  const profile = side === "left" || side === "right";
  const profileShadeId = useId();
  const zones = zonesByView[side];
  const figure = useRef<SVGSVGElement>(null);
  const drag = useRef<{ id: number; x: number; y: number } | null>(null);
  const suppressClick = useRef(false);

  const turnAnimation = useRef<Animation | null>(null);
  useEffect(() => () => turnAnimation.current?.cancel(), []);

  function turn(next: BodyMapSide, direction: number, startAngle = 0) {
    if (side === next) return;
    turnAnimation.current?.cancel();
    const svg = figure.current;
    if (!svg?.animate || window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) {
      onSideChange(next);
      return;
    }
    const perspective = (angle: number) => `perspective(850px) rotateY(${angle}deg)`;
    const outgoing = svg.animate([
      { transform: perspective(startAngle), opacity: 1 },
      { transform: perspective(-direction * 74), opacity: 0.18 },
    ], { duration: 105, easing: "ease-in" });
    turnAnimation.current = outgoing;
    outgoing.onfinish = () => {
      onSideChange(next);
      turnAnimation.current = svg.animate([
        { transform: perspective(direction * 74), opacity: 0.18 },
        { transform: perspective(0), opacity: 1 },
      ], { duration: 160, easing: "ease-out" });
    };
  }

  function dragAngle(dx: number) {
    return Math.max(-58, Math.min(58, dx / 2));
  }

  function endDrag(event: PointerEvent<SVGSVGElement>) {
    if (drag.current?.id !== event.pointerId) return;
    const dx = event.clientX - drag.current.x;
    const dy = event.clientY - drag.current.y;
    drag.current = null;
    event.currentTarget.style.removeProperty("transform");
    if (event.type === "pointercancel") return;
    if (event.pointerType === "touch" && !suppressClick.current && Math.hypot(dx, dy) < 8) {
      const key = (event.target as Element).closest<SVGGElement>("[data-zone]")?.dataset.zone;
      if (key && zones[key]) {
        suppressClick.current = true;
        // The tap already selected a region. Cancel the mouse click a browser
        // can synthesize after the map is replaced by the next part of the form.
        document.addEventListener("touchend", event => event.preventDefault(), {
          capture: true, once: true, passive: false, signal: AbortSignal.timeout(300),
        });
        choose(key, zones[key]);
      }
      return;
    }
    if (Math.abs(dx) < 32 || Math.abs(dx) <= Math.abs(dy)) return;
    suppressClick.current = true;
    const step = dx < 0 ? 1 : -1;
    turn(views[(views.indexOf(side) + step + views.length) % views.length], step, dragAngle(dx));
  }
  const activeSelection = selections.find(selection => selection.active !== false);
  const regions = Object.entries(zones);
  const visibleZones = regions.filter(([key, zone]) =>
    zone.layer === layer || zone.layer === "both" || findSelectionForZone(selections, key),
  );
  function choose(key: string, zone: Zone) {
    onZoneSelect(key, zone.label);
  }
  return (
    <div className="body-map-panel body-map-tap-first" data-active-side={side} data-active-layer={layer}>
      <div className="body-map-segments body-map-view-segments" role="group" aria-label="Body view">
        {views.map(view => (
          <button key={view} type="button" aria-pressed={side === view}
            onClick={() => turn(view, (views.indexOf(view) - views.indexOf(side) + 4) % 4 === 3 ? -1 : 1)}>
            {viewNames[view]}
          </button>
        ))}
      </div>
      <div className="body-map-segments" role="group" aria-label="Anatomy layer">
        {(["muscle", "joint"] as const).map((anatomy) => (
          <button key={anatomy} type="button" aria-pressed={layer === anatomy}
            onClick={() => { setLayer(anatomy); }}>
            {anatomy === "muscle" ? "Muscles" : "Joints & bones"}
          </button>
        ))}
      </div>
      <div className="body-map-svg-stack">
        <div className="body-map-svg-wrap">
          <div className="body-map-laterality" aria-hidden="true" hidden={profile}>
            <span>{side === "front" ? "R" : "L"}</span><span>{side === "front" ? "L" : "R"}</span>
          </div>
          <svg ref={figure} viewBox="0 0 180 316" role="group" data-profile={profile || undefined}
            onPointerDown={event => {
              if (!event.isPrimary || event.button !== 0) return;
              suppressClick.current = false;
              drag.current = { id: event.pointerId, x: event.clientX, y: event.clientY };
            }}
            onPointerMove={event => {
              if (drag.current?.id !== event.pointerId) return;
              const dx = event.clientX - drag.current.x;
              if (Math.abs(dx) < 8 || Math.abs(dx) < Math.abs(event.clientY - drag.current.y)) return;
              event.currentTarget.setPointerCapture(event.pointerId);
              suppressClick.current = true;
              if (!window.matchMedia("(prefers-reduced-motion: reduce)").matches)
                event.currentTarget.style.transform = `perspective(850px) rotateY(${dragAngle(dx)}deg)`;
            }}
            onPointerUp={endDrag} onPointerCancel={endDrag}
            onClickCapture={event => { if (suppressClick.current && event.detail) event.stopPropagation(); }} aria-label={`${side} body map for injury selection`}>
            <g transform={side === "right" ? "translate(180 0) scale(-1 1)" : undefined}>
              {profile ? <>
                <defs>
                  <linearGradient id={profileShadeId}>
                    <stop offset="0%" className="body-map-profile-light" />
                    <stop offset="55%" className="body-map-profile-middle" />
                    <stop offset="100%" className="body-map-profile-dark" />
                  </linearGradient>
                </defs>
                <g className="body-map-silhouette" aria-hidden="true">
                  <path d={profileFarLeg} className="body-map-profile-far" />
                  <path d={profileArm} transform="rotate(-9 93 66) translate(7 -4)" className="body-map-profile-far" />
                  <path d={profileOutline} fill={`url(#${profileShadeId})`} />
                  <path d={profileArm} transform={profileArmPose} fill={`url(#${profileShadeId})`} />
                </g>
                <g className="body-map-contours" aria-hidden="true">
                  <path d={profileContours} />
                  <path d={profileArmContours} transform={profileArmPose} />
                </g>
              </> : <Figure />}
              {!profile && layer === "joint" ? <g className="body-map-contours body-map-joint-guides" aria-hidden="true">
                <path d="M56 68L39 118L29 156 M124 68L141 118L151 156 M70 155L75 220L75 282 M110 155L105 220L105 282" />
              </g> : null}
              {visibleZones.map(([key, zone]) => {
                const region = key.replace(/^[lr]_/, "");
                const selection = findSelectionForZone(selections, key);
                const used = Boolean(selection);
                const joint = zone.layer === "joint" || (layer === "joint" && zone.layer === "both" && key !== "head" && key !== "upper_back" && key !== "lower_back");
                const rx = zone.rx ?? 7; const ry = zone.ry ?? 7;
                return (
                  <g key={key} data-zone={key} transform={profile && profileArmRegions.has(region) ? profileArmPose : undefined}
                    role="button" tabIndex={0} aria-label={zone.label} aria-pressed={used}
                    className="body-map-zone-group" data-existing={selection?.active === false || undefined}
                    onClick={() => choose(key, zone)}
                    onKeyDown={(event) => {
                      if (event.key === "Enter" || event.key === " ") {
                        event.preventDefault(); choose(key, zone);
                      }
                    }}>
                    {selection?.severity ? <desc>{selection.severity} severity</desc> : null}
                    <ellipse cx={zone.cx} cy={zone.cy} rx={Math.max(rx, zone.r)} ry={Math.max(ry, zone.r)} className="body-map-zone-hit" />
                    {profile ? <path d={profileRegions[region][2]} className={`body-map-zone ${used ? "body-map-zone-used" : ""}`} /> : <Region name={key} zone={zone} className={`body-map-zone ${joint ? "body-map-zone-joint" : ""} ${used ? "body-map-zone-used" : ""}`} />}
                    {used ? <circle cx={zone.cx} cy={zone.cy} r={2.3} className="body-map-zone-dot" /> : null}
                  </g>
                );
              })}
              {!profile && <AnatomyLines side={side} />}
            </g>
          </svg>
        </div>
      </div>
      {activeSelection?.label && (
        <p className="body-map-selected-area">{activeSelection.label}</p>
      )}
      {showRegionSearch && <div className="body-map-region-picker">
        <div className="body-map-search-field">
          <svg aria-hidden="true" viewBox="0 0 20 20"><circle cx="8.5" cy="8.5" r="4.75" /><path d="m12 12 4 4" /></svg>
          <input aria-label="Search body area" type="search" maxLength={40} autoComplete="off" placeholder="Search body area"
            value={regionQuery} onChange={event => setRegionQuery(event.target.value)}
            onKeyDown={event => {
              if (event.key !== "Enter" || event.nativeEvent.isComposing) return;
              event.preventDefault();
              if (matches.length === 1) choose(matches[0].key, matches[0].zone);
            }} />
        </div>
        <div className="body-map-region-list" role="group" aria-label="Matching body areas">
          {matches.map(({ key, zone }) => <button key={key} type="button" aria-label={`Choose ${zone.label}`}
            aria-pressed={Boolean(findSelectionForZone(selections, key))}
            onClick={() => choose(key, zone)}>{zone.label}</button>)}
        </div>
        <p className="body-map-search-status" role="status">
          {regionQuery.trim() && !matches.length ? "No matching area. Try another spelling or enter it manually." : ""}
        </p>
      </div>}
    </div>
  );
}
