"use client";

import { type FormEvent, useEffect, useId, useRef, useState } from "react";

import {
  BodyMap,
  injuryOpeningView,
  recognizedBodyMapZone,
  RegionThumbnail,
  type BodyMapSelection,
  type BodyMapSeverity,
  type BodyMapSide,
} from "@/components/body-map";
import { InjuryNoteLookup } from "@/components/injury-note-lookup";
import { DiscoveryHint } from "@/components/once-hint";
import { LevelSlider } from "@/components/rating-controls";
import { Collapse } from "@/components/today/collapse";
import { InjuryTypeIcon, displayedInjuryType } from "./injury-type-icon";
import { InjuryChevron, InjuryDetailSheet } from "@/components/today/injury-detail-sheet";
import { EffectiveClinicianClearanceStatus, InjuryCareStatus, InjuryClearance, injuryClearanceLabel, formatNextDay, openPrescribedRehab, rehabReservedBySession } from "@/components/today/injury-care-status";
import { RehabProgressStatus, RehabStageMeter, rehabStageLabel, rehabSafetyHold } from "@/components/today/rehab-progress-status";
import { SegmentGroup } from "@/components/today/segment-group";
import { useToast } from "@/components/toast-provider";
import { submitTodayInjuryCheckin, submitInjuryEpisodeObservation } from "@/lib/api";
import { normalizeInjuryLabel, resolveInjuryTypeLabel } from "@/lib/injury-display";
import { INJURY_IMPACT_OPTIONS, injuryImpactRiseText, readInjuryImpact, writeInjuryImpact, type InjuryImpact } from "@/lib/injury-impact";
import { TODAY_INJURY_MAX_WORDS } from "@/lib/input-limits";
import {
  NO_TODAY_INJURY_TYPE,
  TODAY_INJURY_TYPE_OPTIONS,
  TODAY_OTHER_INJURY_TYPES,
  type TodayInjuryTypeSelection,
  type TodayOtherInjuryType,
  composeTodayInjuryDescription,
  readAchillesSite, stripAchillesSite, writeAchillesSite, type AchillesSite,
  readElbowSite, stripElbowSite, writeElbowSite, type ElbowSite,
  stripAnkleScope,
  readShoulderScope, stripShoulderScope, writeShoulderScope, type ShoulderScope,
  getTodayOtherInjuryTypes,
  readTodayOtherInjuryType,
  recognizedTodayInjuryType,
  isInjuryEntryLimited,
  limitInjuryEntryText,
} from "@/lib/today-injury-input";
import type {
  Coverable,
  Drainage,
  FrictionOrContactProblem,
  InjuryFlagRecord,
  InjuryFlagSeverity,
  SkinIntegrity,
  SurfaceInjuryClass,
  TodayInjuryCheckinStatus,
  TodayInjuryDeclaration,
  TodayCommandView,
} from "@/lib/types";
import { getTierMeta, type TodayDecisionTier } from "@/lib/today";
import { XP_TOAST_KEYS } from "@/lib/xp-events";

const INJURY_STATUS_ACTIONS: Array<{ value: TodayInjuryCheckinStatus; label: string }> = [
  { value: "improving", label: "Better" },
  { value: "ongoing", label: "Same" },
  { value: "worse", label: "Worse" },
];

// Surface (skin) follow-up ----------------------------------------------------
// A blister, graze or cut is routed by what the skin is doing, not by a blanket
// "injury" rule — so the five skin questions are asked as soon as one is ADDED,
// rather than lying dormant until it is later marked worse or easing. They are
// never shown for other injuries.
//
// The same answers are what a wound is still restricted BY, so they also need a
// way back down: an injury currently held at "no contact" or "needs checking"
// gets a shortened recheck on Easing / Same, which is how an open blister that
// has closed over stops blocking contact. Nothing is ever cleared without the
// athlete confirming it — the recheck opens pre-filled with what is on record.
//
// The three follow-up modes differ only in framing and in the check-in status
// they report: "initial" captures a freshly added wound's baseline (reported
// ``ongoing`` — nothing has changed), "worse" is the way up, "recheck" the way
// back down.
type SurfaceFollowUpMode = "initial" | "worse" | "recheck";

const SURFACE_FOLLOW_UP_STATUS: Record<SurfaceFollowUpMode, TodayInjuryCheckinStatus> = {
  initial: "ongoing",
  worse: "worse",
  recheck: "improving",
};

/** Backend classes that mean "this is a skin injury we route by skin answers". */
const SURFACE_FOLLOW_UP_CLASSES = new Set([
  "stable_surface",
  "surface_local_restriction",
  "surface_no_contact",
]);

/** Classes where the stored skin state is actively restricting training, so an
 * improving report has to say what changed before the restriction can lift. */
const SURFACE_RECHECK_CLASSES = new Set(["surface_no_contact", "surface_medical_review"]);

function needsSurfaceFollowUp(injury: InjuryFlagRecord): boolean {
  return SURFACE_FOLLOW_UP_CLASSES.has(injury.surface_class ?? "non_surface");
}

function needsSurfaceRecheck(injury: InjuryFlagRecord): boolean {
  return SURFACE_RECHECK_CLASSES.has(injury.surface_class ?? "non_surface");
}

/** Bleeding and leaking read as one question to the athlete; the answer maps to
 * the two structured fields the backend routes on. */
type BleedAnswer = "no" | "controlled" | "leaking" | "uncontrolled";

const BLEED_ANSWER_FIELDS: Record<
  BleedAnswer,
  Pick<TodayInjuryDeclaration, "bleeding_status" | "drainage">
> = {
  no: { bleeding_status: "none", drainage: "none" },
  controlled: { bleeding_status: "controlled", drainage: "none" },
  leaking: { bleeding_status: "controlled", drainage: "present" },
  uncontrolled: { bleeding_status: "uncontrolled", drainage: "unknown" },
};

const SKIN_INTEGRITY_OPTIONS: Array<{ value: SkinIntegrity; label: string }> = [
  { value: "intact", label: "Still closed" },
  { value: "open", label: "Open or burst" },
  { value: "unknown", label: "Not sure" },
];

const BLEED_OPTIONS: Array<{ value: BleedAnswer; label: string }> = [
  { value: "no", label: "No" },
  { value: "controlled", label: "A little, stops" },
  { value: "leaking", label: "Weeping" },
  { value: "uncontrolled", label: "Won't stop" },
];

const INFECTION_SIGN_OPTIONS: Array<{ value: string; label: string }> = [
  { value: "spreading_redness", label: "Spreading redness" },
  { value: "pus", label: "Pus" },
  { value: "heat_or_swelling", label: "Hot or swollen" },
  { value: "fever", label: "Fever" },
];

const COVERABLE_OPTIONS: Array<{ value: Coverable; label: string }> = [
  { value: "yes", label: "Yes" },
  { value: "no", label: "No" },
  { value: "unknown", label: "Not sure" },
];

const FRICTION_OPTIONS: Array<{ value: FrictionOrContactProblem; label: string }> = [
  { value: "yes", label: "Yes" },
  { value: "no", label: "No" },
  { value: "unknown", label: "Not sure" },
];

type SurfaceFollowUpAnswers = {
  skin_integrity: SkinIntegrity;
  bleed: BleedAnswer;
  // Bleeding and drainage are one question to the athlete but two stored facts,
  // and "Won't stop" does not say anything about drainage. These two remember
  // what was on record so an untouched recheck can send the stored drainage back
  // instead of overwriting a recorded "present" with "unknown".
  initialBleed: BleedAnswer;
  storedDrainage: Drainage | null;
  infection_signs: string[];
  coverable: Coverable;
  friction_or_contact_problem: FrictionOrContactProblem;
};

const EMPTY_SURFACE_ANSWERS: SurfaceFollowUpAnswers = {
  skin_integrity: "unknown",
  bleed: "no",
  initialBleed: "no",
  storedDrainage: null,
  infection_signs: [],
  coverable: "unknown",
  friction_or_contact_problem: "unknown",
};

/** Open the follow-up on what is already on record, not on blanks.
 *
 * This is what keeps a recheck from silently clearing an infection sign or a
 * bleeding answer the athlete never revisited: every field starts where the
 * backend has it, and only what they change is changed. */
function answersFromInjury(injury: InjuryFlagRecord): SurfaceFollowUpAnswers {
  const bleeding = injury.bleeding_status ?? null;
  let bleed: BleedAnswer = EMPTY_SURFACE_ANSWERS.bleed;
  if (bleeding === "uncontrolled") {
    bleed = "uncontrolled";
  } else if (injury.drainage === "present") {
    bleed = "leaking";
  } else if (bleeding === "controlled") {
    bleed = "controlled";
  } else if (bleeding === "none") {
    bleed = "no";
  }
  return {
    skin_integrity: injury.skin_integrity ?? EMPTY_SURFACE_ANSWERS.skin_integrity,
    bleed,
    initialBleed: bleed,
    storedDrainage: injury.drainage ?? null,
    infection_signs: [...(injury.infection_signs ?? [])],
    coverable: injury.coverable ?? EMPTY_SURFACE_ANSWERS.coverable,
    friction_or_contact_problem:
      injury.friction_or_contact_problem ?? EMPTY_SURFACE_ANSWERS.friction_or_contact_problem,
  };
}

function surfaceDeclaration(
  flagId: string,
  status: TodayInjuryCheckinStatus,
  answers: SurfaceFollowUpAnswers,
): TodayInjuryDeclaration {
  const bleedFields = BLEED_ANSWER_FIELDS[answers.bleed];
  // The athlete did not revisit the bleeding question, so the drainage already
  // on record still stands. Sending the canonical mapping's drainage here would
  // downgrade a stored "present" to "unknown" on an otherwise untouched recheck
  // — losing a safety signal nobody asked to change.
  const drainageUntouched = answers.bleed === answers.initialBleed && answers.storedDrainage !== null;
  return {
    flag_id: flagId,
    status,
    skin_integrity: answers.skin_integrity,
    infection_signs: answers.infection_signs,
    coverable: answers.coverable,
    // Asked on the way back down as well as the way up. Friction is what holds a
    // closed wound at a local restriction, so a recheck that could not answer it
    // left that restriction — and the severity floor under it — with no way to
    // lift. The form opens pre-filled from the record, so leaving it alone still
    // preserves the stored answer.
    friction_or_contact_problem: answers.friction_or_contact_problem,
    ...bleedFields,
    ...(drainageUntouched ? { drainage: answers.storedDrainage as Drainage } : {}),
  };
}

const BODY_MAP_SEVERITY_BY_FLAG: Record<InjuryFlagSeverity, BodyMapSeverity> = {
  mild: "low",
  moderate: "moderate",
  severe: "high",
};

export function getInjuryLabel(injury: InjuryFlagRecord): string {
  // Prefer the server-computed label (built from the shared injury synonym
  // logic) so the card matches the reminder and never re-parses raw words.
  const serverLabel = injury.label?.trim();
  if (serverLabel) {
    return serverLabel;
  }
  const raw = injury.body_area?.trim() || injury.description?.trim();
  return normalizeInjuryLabel(raw) || "Injury";
}

function getInjuryType(injury: InjuryFlagRecord): string {
  // Guided intake stores its structured read of the injury in the description
  // (the taxonomy family plus its `family:specific` pair), so the raw field
  // leaks planner vocabulary — "Right shoulder: blister. surface injury.
  // surface injury:blister". The athlete gets the condition and their own
  // words; the routing keys stay internal.
  return resolveInjuryTypeLabel(injury.description, {
    bodyArea: injury.body_area,
    label: injury.label,
  });
}

/** The injury's region thumbnail with its type icon: one badge wherever an
 * injury is listed (the Injuries card, the Skin Care Routine). */
export function InjuryRegionIcon({ injury }: { injury: InjuryFlagRecord }) {
  const label = getInjuryLabel(injury);
  return <span className="today-injury-summary-icon" aria-hidden="true">
    <RegionThumbnail area={injury.body_area} location={injury.canonical_location ?? injury.body_region} laterality={injury.side} />
    <InjuryTypeIcon type={displayedInjuryType(injury, label, getInjuryType(injury))} />
  </span>;
}

const injuryTypeOptions = TODAY_INJURY_TYPE_OPTIONS.map(option => ({
  ...option, icon: <InjuryTypeIcon type={option.value} />,
}));

type SurfaceGuidance = {
  label: string;
  message: string;
  tone: "caution" | "danger";
};

const SURFACE_GUIDANCE: Partial<Record<SurfaceInjuryClass, SurfaceGuidance>> = {
  surface_medical_review: {
    label: "Check before training",
    message: "This skin injury needs checking before training.",
    tone: "danger",
  },
  surface_no_contact: {
    label: "Contact restriction",
    message: "Keep contact off it until the skin is closed and coverable.",
    tone: "caution",
  },
  surface_local_restriction: {
    label: "Protect the area",
    message: "Protect it from rubbing or contact.",
    tone: "caution",
  },
};

/** Persistent, injury-owned guidance. The main Today decision remains the only
 * session-level command; this only states the current local skin restriction. */
function getSurfaceGuidance(injury: InjuryFlagRecord): SurfaceGuidance | null {
  return SURFACE_GUIDANCE[injury.surface_class ?? "non_surface"] ?? null;
}

/**
 * Daily injury check-in. Each open injury can be marked easing / same / worse /
 * resolved (a per-injury update), and new injuries can be added. Writes reconcile
 * the athlete's injury_flags server-side so a resolved injury clears and a new one
 * is tracked — the data the dynamic plan engine will later read. It also feeds the
 * risk watch, so the badge stays live while any injury is open.
 */
/** Today's training decision as Today rendered it. A new object per Today
 * state, so the same object before and after a save means nothing reloaded. */
export type TrainingSummary = { tier: TodayDecisionTier; held: boolean; prescription: string };

/** What a save changed about today's training, read from the Today states
 * before and after it. Null when no newer state arrived: nothing is claimed. */
export function trainingChangeText(before: TrainingSummary | null | undefined,
  after: TrainingSummary | null | undefined): string | null {
  if (!before || !after || before === after) return null;
  if (before.tier !== after.tier) {
    return `Today's guidance changed: ${getTierMeta(before.tier).label} → ${getTierMeta(after.tier).label}.`;
  }
  if (before.held !== after.held) {
    return after.held ? "Today's session is now on hold." : "Today's session is no longer on hold.";
  }
  if (before.prescription !== after.prescription) return "Today's session was adjusted.";
  return "No change to today's training.";
}

export function TodayInjuryManager({
  openInjuries,
  trainingDay,
  rehabTargets = {},
  effectiveClearance,
  delayedPrompts = [],
  todaySafetyNoticeInjuryId = null,
  healthConsentGranted = false,
  token,
  onRefresh,
  trainingSummary = null,
}: {
  openInjuries: InjuryFlagRecord[];
  trainingDay: string;
  rehabTargets?: Record<string, string>;
  effectiveClearance?: TodayCommandView["effective_clinician_clearance"];
  delayedPrompts?: TodayCommandView["delayed_rehab_prompts"];
  /** The injury whose skin instruction Today's main advice already shows. */
  todaySafetyNoticeInjuryId?: string | null;
  token: string;
  healthConsentGranted?: boolean;
  onRefresh: () => Promise<void>;
  /** Today's training decision, one object per loaded Today state. */
  trainingSummary?: TrainingSummary | null;
}) {
  const { showToast } = useToast();
  // A saved update is confirmed once the refreshed Today has rendered, so the
  // message can say what that refresh actually changed about training.
  const [savedConfirmation, setSavedConfirmation] = useState<{ text: string; before: TrainingSummary | null; xp?: boolean } | null>(null);
  const shownConfirmation = useRef<object | null>(null);
  useEffect(() => {
    if (!savedConfirmation || shownConfirmation.current === savedConfirmation) return;
    shownConfirmation.current = savedConfirmation;
    const change = trainingChangeText(savedConfirmation.before, trainingSummary);
    showToast(change ? `${savedConfirmation.text} ${change}` : savedConfirmation.text,
      savedConfirmation.xp ? { tone: "success", mergeKeys: XP_TOAST_KEYS.injury } : { tone: "success" });
  }, [savedConfirmation, trainingSummary, showToast]);
  const [pendingFlagId, setPendingFlagId] = useState<string | null>(null);
  const writeInFlight = useRef(false);
  const [checkins, setCheckins] = useState<Record<string, {
    status: TodayInjuryCheckinStatus;
    rehabCompleted: boolean;
    // The value is the response still to send. Null means it was accepted.
    rehabResponses: Record<string, TodayInjuryCheckinStatus | null>;
  }>>({});
  const [confirmingClearId, setConfirmingClearId] = useState<string | null>(null);
  const [detailsId, setDetailsId] = useState<string | null>(null);
  const [detailsCovered, setDetailsCovered] = useState(false);
  const addTriggerRef = useRef<HTMLButtonElement>(null);
  function checkinKey(injury: InjuryFlagRecord) {
    return `${trainingDay}:${injury.id}:${injury.episode_id ?? ""}`;
  }
  // A skin injury needs its skin state before a report can be routed — on the
  // way up (worse) and on the way back down (a restricted wound reported easing
  // or the same). This holds the flag id, which report it belongs to, and the
  // answers so far. Nothing is sent — and nothing is marked selected — until it
  // is submitted.
  const [surfaceFollowUpId, setSurfaceFollowUpId] = useState<string | null>(null);
  const [surfaceFollowUpMode, setSurfaceFollowUpMode] = useState<SurfaceFollowUpMode>("worse");
  const [surfaceAnswers, setSurfaceAnswers] = useState<SurfaceFollowUpAnswers>(
    EMPTY_SURFACE_ANSWERS,
  );
  const [surfaceSignsOpen, setSurfaceSignsOpen] = useState(false);
  const surfaceFollowUpStatus = SURFACE_FOLLOW_UP_STATUS[surfaceFollowUpMode];
  const isSurfaceRecheck = surfaceFollowUpMode === "recheck";
  const isSurfaceInitial = surfaceFollowUpMode === "initial";
  const [isAddFormOpen, setIsAddFormOpen] = useState(false);
  const [isAdding, setIsAdding] = useState(false);
  const [editingFlagId, setEditingFlagId] = useState<string | null>(null);
  const [newArea, setNewArea] = useState("");
  const [newRegion, setNewRegion] = useState("");
  const [newLaterality, setNewLaterality] = useState<string | null>(null);
  const [newImpact, setNewImpact] = useState<InjuryImpact | "">("");
  const newSeverity = INJURY_IMPACT_OPTIONS.find((option) => option.value === newImpact)?.flagSeverity ?? "moderate";
  const [manualArea, setManualArea] = useState(false);
  const [manualText, setManualText] = useState("");
  const areaLookupRef = useRef<HTMLButtonElement>(null);
  const [notesOpen, setNotesOpen] = useState(false);
  const [newType, setNewType] = useState<TodayInjuryTypeSelection>(NO_TODAY_INJURY_TYPE);
  // The more specific type picked under "Other" ("" = something else, described in the note).
  const [newOtherType, setNewOtherType] = useState<TodayOtherInjuryType | "">("");
  const [newDetail, setNewDetail] = useState("");
  const [achillesSite, setAchillesSite] = useState<AchillesSite>("unknown");
  const [elbowSite, setElbowSite] = useState<ElbowSite>("unknown");
  const [shoulderScope, setShoulderScope] = useState<ShoulderScope>("unknown");
  // Whether the last edit hit the word/character cap, so the hint can explain the
  // trim instead of a word silently vanishing.
  const [areaLimited, setAreaLimited] = useState(false);
  const [detailLimited, setDetailLimited] = useState(false);
  const [newZone, setNewZone] = useState("");
  const [bodyMapVisible, setBodyMapVisible] = useState(true);
  const [bodyMapSide, setBodyMapSide] = useState<BodyMapSide>("front");
  // Which required answer stopped the last submit attempt. Both the area and
  // the type are required and neither has a default, so a form that only
  // disabled its own submit button left the athlete tapping a dead control
  // with nothing on screen naming what was missing.
  const [addMissing, setAddMissing] = useState<"area" | "type" | "impact" | null>(null);
  const areaInputRef = useRef<HTMLInputElement>(null);
  const typeGroupRef = useRef<HTMLDivElement>(null);
  const addFormId = useId();
  const addErrorId = useId();
  const impactGroupRef = useRef<HTMLDivElement>(null);
  const addFormRef = useRef<HTMLFormElement>(null);
  const selectingLocation = bodyMapVisible || manualArea || !newArea.trim();
  useEffect(() => {
    if (isAddFormOpen && !selectingLocation) {
      // Replacing the map shortens this same scroller. Reset its position and
      // move keyboard focus without scrolling the page behind the sheet.
      addFormRef.current?.scrollTo?.({ top: 0 });
      typeGroupRef.current?.focus({ preventScroll: true });
    }
  }, [isAddFormOpen, selectingLocation]);
  const mapRef = useRef<HTMLDivElement>(null);

  const newInjurySelections: BodyMapSelection[] = newArea.trim()
    ? [
        {
          zone: newZone || undefined,
          label: newArea.trim(),
          location: newRegion || undefined,
          laterality: newLaterality,
          severity: BODY_MAP_SEVERITY_BY_FLAG[newSeverity],
        },
      ]
    : [];

  async function submit(injuries: TodayInjuryDeclaration[], refreshAfterSave = true) {
    const response = await submitTodayInjuryCheckin(token, { injuries });
    if (refreshAfterSave) await onRefresh();
    return response;
  }

  /** Send one per-injury update. The button only reads as selected AFTER the
   * backend confirms it: an optimistic tick on a request that then fails told
   * the athlete their injury was logged when nothing was saved. Returns whether
   * the write succeeded so callers can keep a follow-up open on failure. */
  async function saveRehabResponses(
    injury: InjuryFlagRecord,
    responses: ReadonlyArray<readonly [string, TodayInjuryCheckinStatus]>,
  ) {
    const results: Record<string, TodayInjuryCheckinStatus | null> = {};
    if (!injury.episode_id) return results;
    for (const [exposureId, status] of responses) {
      try {
        await submitInjuryEpisodeObservation(token, {
          injury_id: injury.id, injury_episode_id: injury.episode_id, exposure_id: exposureId,
          event_type: "delayed_rehab_response",
          response: status === "improving" ? "better" : status === "worse" ? "worse" : "same",
        });
        results[exposureId] = null;
      } catch {
        results[exposureId] = status;
      }
    }
    return results;
  }

  async function refreshInjury(): Promise<boolean> {
    try {
      await onRefresh();
      return true;
    } catch {
      showToast("Injury saved. Could not refresh Today.", { tone: "error" });
      return false;
    } finally {
      // Release the guard even if the Today refresh fails.
      writeInFlight.current = false;
      setPendingFlagId(null);
    }
  }

  async function retryRehabResponses(injury: InjuryFlagRecord, exposureIds: string[]) {
    const key = checkinKey(injury);
    const saved = checkins[key];
    if (!saved || writeInFlight.current) return;
    const responses = exposureIds.flatMap(exposureId => {
      const status = saved.rehabResponses[exposureId];
      return status ? [[exposureId, status] as const] : [];
    });
    if (!responses.length) return;
    writeInFlight.current = true;
    setPendingFlagId(injury.id);
    try {
      const results = await saveRehabResponses(injury, responses);
      setCheckins(current => ({ ...current, [key]: { ...saved, rehabResponses: { ...saved.rehabResponses, ...results } } }));
      const stillPending = Object.values(results).some(Boolean);
      showToast(stillPending ? "Could not save your rehab response. Try again." : "Rehab response saved.",
        { tone: stillPending ? "error" : "success" });
    } finally {
      await refreshInjury();
    }
  }

  async function updateInjury(
    flagId: string,
    status: TodayInjuryCheckinStatus,
    declaration?: TodayInjuryDeclaration,
  ): Promise<boolean> {
    const injury = openInjuries.find(item => item.id === flagId);
    if (writeInFlight.current || !injury) return false;
    writeInFlight.current = true;
    setPendingFlagId(flagId);
    let injurySaved = false;
    let confirmation: string | null = null;
    const before = trainingSummary;
    try {
      const response = await submit([declaration ?? { flag_id: flagId, status }], false);
      injurySaved = true;
      const updated = response.open_injuries.find(item => item.id === flagId);
      let responseNeedsRetry = false;
      // A changed episode cannot inherit this answer or yesterday's response.
      if (status !== "resolved" && updated && (updated.episode_id ?? null) === (injury.episode_id ?? null)) {
        const key = checkinKey(injury);
        const previousResponses = checkins[key]?.rehabResponses ?? {};
        const responses = delayedPrompts.filter(prompt => prompt.injury_id === flagId
          && prompt.injury_episode_id === updated.episode_id && !Object.hasOwn(previousResponses, prompt.exposure_id))
          .map(prompt => [prompt.exposure_id, status] as const);
        const results = await saveRehabResponses(updated, responses);
        setCheckins(current => ({
          ...current,
          [key]: {
            status,
            rehabCompleted: injury.rehab_decision?.schedule?.state === "already_completed"
              && !rehabReservedBySession(injury),
            rehabResponses: { ...previousResponses, ...results },
          },
        }));
        responseNeedsRetry = Object.values(results).some(Boolean);
      }
      const severityRaised =
        updated
          ? ["mild", "moderate", "severe"].indexOf(updated.severity) >
            ["mild", "moderate", "severe"].indexOf(injury.severity)
          : false;
      if (status !== "resolved" && updated?.surface_class === "surface_medical_review") {
        showToast(
          severityRaised
            ? `Severity raised to ${updated.severity}. This skin injury needs checking.`
            : "This skin injury needs checking before training.",
          { tone: "info" },
        );
      } else if (status !== "resolved" && updated?.surface_class === "surface_no_contact") {
        showToast("Injury updated. Keep contact off it until the skin is closed and coverable.", {
          tone: "info",
        });
      } else if (
        status !== "resolved" &&
        updated?.surface_class === "surface_local_restriction"
      ) {
        showToast("Injury updated. Protect it from rubbing or contact.", { tone: "info" });
      } else if (!responseNeedsRetry) {
        confirmation = status === "resolved" ? "Injury resolved." : "Injury updated.";
      }
      if (responseNeedsRetry) {
        showToast("Injury updated. Retry the rehab response to finish your check-in.", { tone: "error" });
      }
      return true;
    } catch (error) {
      showToast(error instanceof Error ? error.message : "Injury update failed.", { tone: "error" });
      return false;
    } finally {
      // One fresh command after both writes, including a failed delayed answer.
      // Do not spend a full Today build between two parts of the same tap.
      if (injurySaved) {
        // Resolving the last injury without consent removes this panel on
        // refresh, so that confirmation is shown now, without a training claim.
        const panelLeaves = status === "resolved" && !healthConsentGranted && openInjuries.length === 1;
        if (confirmation && panelLeaves) showToast(confirmation, { tone: "success" });
        if (await refreshInjury() && confirmation && !panelLeaves) setSavedConfirmation({ text: confirmation, before });
      } else {
        writeInFlight.current = false;
        setPendingFlagId(null);
      }
    }
  }

  // Better/Same apply straight away. "Resolved" routes through a
  // confirmation because it removes the injury from tracking, and "Worse" on a
  // known skin injury routes through the surface follow-up, because how a wound
  // is worse (open? bleeding? coverable?) is what decides whether anything about
  // today's session actually changes.
  function openSurfaceFollowUp(injury: InjuryFlagRecord, mode: SurfaceFollowUpMode) {
    setConfirmingClearId(null);
    // Pre-filled with what is on record, so an untouched answer is preserved
    // rather than blanked by the act of rechecking. (A freshly added injury has
    // nothing on record yet, so this opens on blanks — the baseline to capture.)
    const answers = answersFromInjury(injury);
    setSurfaceAnswers(answers);
    setSurfaceSignsOpen(answers.infection_signs.length > 0);
    setSurfaceFollowUpMode(mode);
    setSurfaceFollowUpId(injury.id);
  }

  function handleInjuryAction(injury: InjuryFlagRecord, status: TodayInjuryCheckinStatus) {
    // A write is already in flight. updateInjury would refuse this one anyway,
    // but the handler would first tear down whatever follow-up or confirmation
    // is open — so a click on a second row silently discarded the surface
    // answers being filled in on the first. Refuse before touching any state.
    if (writeInFlight.current) return;
    if (status === "resolved") {
      setSurfaceFollowUpId(null);
      setConfirmingClearId(injury.id);
      return;
    }
    if (status === "worse" && needsSurfaceFollowUp(injury)) {
      openSurfaceFollowUp(injury, "worse");
      return;
    }
    // An easing report on a wound that is currently restricting training has to
    // say what the skin is doing now — otherwise the restriction would either
    // stick forever or lift on nothing.
    if (status !== "worse" && needsSurfaceRecheck(injury)) {
      openSurfaceFollowUp(injury, "recheck");
      return;
    }
    // Choosing a different answer abandons any pending confirmation/follow-up.
    setConfirmingClearId(null);
    setSurfaceFollowUpId(null);
    void updateInjury(injury.id, status);
  }

  async function confirmClear(flagId: string) {
    const saved = await updateInjury(flagId, "resolved");
    if (saved) {
      setConfirmingClearId(null);
      setDetailsId(null);
      queueMicrotask(() => addTriggerRef.current?.focus({ preventScroll: true }));
    }
  }

  async function submitSurfaceFollowUp(flagId: string) {
    const status = surfaceFollowUpStatus;
    const saved = await updateInjury(
      flagId,
      status,
      surfaceDeclaration(flagId, status, surfaceAnswers),
    );
    if (saved) {
      setSurfaceFollowUpId(null);
    }
  }

  function toggleInfectionSign(value: string) {
    setSurfaceAnswers((current) => ({
      ...current,
      infection_signs: current.infection_signs.includes(value)
        ? current.infection_signs.filter((sign) => sign !== value)
        : [...current.infection_signs, value],
    }));
  }

  async function addInjury(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const before = trainingSummary;
    if (isAdding) {
      return;
    }
    if (selectingLocation && manualArea) { areaLookupRef.current?.click(); return; }
    const area = newArea.trim();
    // A type is a required, explicit choice — an area alone cannot submit a blank
    // report. ("Other" is a valid choice; it just carries no condition word.)
    // Say which answer is missing and put the cursor on it, rather than refusing
    // the submit silently.
    if (!area) {
      setAddMissing("area");
      if (manualArea) areaInputRef.current?.focus();
      else mapRef.current?.querySelector<SVGElement>('[role="button"]')?.focus();
      return;
    }
    if (selectingLocation) {
      setManualArea(false);
      setBodyMapVisible(false);
      return;
    }
    if (!newType) {
      setAddMissing("type");
      typeGroupRef.current?.querySelector("button")?.focus();
      return;
    }
    if (!newImpact) {
      setAddMissing("impact");
      impactGroupRef.current?.querySelector("input")?.focus();
      return;
    }
    setAddMissing(null);
    setIsAdding(true);
    try {
      let description = writeInjuryImpact(composeTodayInjuryDescription({ injuryType: newType, otherType: newOtherType, detail: newDetail }), newImpact);
      if (/achilles/i.test(newRegion || area)) description = writeAchillesSite(description, achillesSite);
      if (/elbow/i.test(newRegion || area) && newOtherType === "tendonitis") description = writeElbowSite(description, elbowSite);
      if (/shoulder/i.test(newRegion || area) && newOtherType === "tendonitis") description = writeShoulderScope(description, shoulderScope);
      // Whatever open injury the reconcile returns that was not here before this
      // add is the flag it just created — that is how we find it to route on.
      const previousIds = new Set(openInjuries.map((injury) => injury.id));
      const response = await submit([
        { ...(editingFlagId ? { flag_id: editingFlagId } : {}), body_area: area, description, severity: newSeverity, status: "ongoing" },
      ]);
      setNewArea(""); setNewRegion(""); setNewLaterality(null);
      setNewImpact("");
      setManualArea(false);
      setNotesOpen(false);
      setBodyMapVisible(true);
      setNewType(NO_TODAY_INJURY_TYPE);
      setNewOtherType("");
      setNewDetail(""); setAchillesSite("unknown"); setElbowSite("unknown"); setShoulderScope("unknown");
      setAreaLimited(false);
      setDetailLimited(false);
      setNewZone("");
      setAddMissing(null);
      setIsAddFormOpen(false);
      setSavedConfirmation({ text: editingFlagId ? "Injury updated." : "Injury added.", before, xp: true });
      setEditingFlagId(null);
      // A skin injury is routed by what the skin is doing, so ask the five
      // surface questions immediately instead of waiting for a later easing /
      // worse report. A wound that already lands in medical review skips the
      // questions — it goes straight to its "get it checked" banner. The
      // follow-up renders on the refreshed row, so it needs the just-created
      // flag id from the response.
      const created = response.open_injuries.find((injury) => !previousIds.has(injury.id));
      if (created && needsSurfaceFollowUp(created)) {
        openSurfaceFollowUp(created, "initial");
      }
    } catch (error) {
      showToast(error instanceof Error ? error.message : "Could not add injury.", { tone: "error" });
    } finally {
      setIsAdding(false);
    }
  }

  function confirmManualArea() {
    if (!manualText.trim()) return;
    setNewArea(manualText.trim()); setNewRegion(""); setNewLaterality(null);
    setBodyMapSide(injuryOpeningView(manualText));
    setNewZone("");
    setManualArea(false);
    setBodyMapVisible(false);
    setAddMissing(null);
  }

  function selectBodyMapZone(zone: string, label: string, recognizedArea?: string) {
    const sameZone = newZone === zone;
    setNewZone(zone);
    setNewLaterality(null);
    setNewRegion(label);
    setAddMissing((current) => (current === "area" ? null : current));
    if (recognizedArea || !sameZone || !newArea.trim()) {
      // Body-map labels go through the same cap as typed text so an inserted label
      // can never exceed the limit either.
      const area = recognizedArea ?? label;
      const limited = limitInjuryEntryText(area);
      setNewArea(limited);
      setAreaLimited(limited !== area);
    }
    setManualArea(false);
    setBodyMapVisible(false);
  }

  // Start a fresh location draft; Change preserves the entered answers.
  function clearBodyMapSelection() {
    setBodyMapSide("front");
    setNewArea(""); setNewRegion(""); setNewLaterality(null);
    setNewZone("");
    setNewImpact("");
    setManualArea(false);
    setNotesOpen(false);
    setBodyMapVisible(true);
    setNewType(NO_TODAY_INJURY_TYPE);
    setNewOtherType("");
    setNewDetail(""); setAchillesSite("unknown"); setElbowSite("unknown"); setShoulderScope("unknown");
    setAreaLimited(false);
    setDetailLimited(false);
    setAddMissing(null);
  }

  function finishTypeChange() {
    const picker = typeGroupRef.current?.querySelector("details");
    if (picker?.open) {
      picker.open = false;
      picker.querySelector("summary")?.focus({ preventScroll: true });
    }
  }

  const nothingFlagged = openInjuries.length === 0 && !effectiveClearance;
  const selectedTypeLabel = newOtherType ? TODAY_OTHER_INJURY_TYPES[newOtherType].label
    : TODAY_INJURY_TYPE_OPTIONS.find(option => option.value === newType)?.label ?? "Choose type";
  const typePicker = <>
    <SegmentGroup
      label="Type"
      value={newType}
      options={injuryTypeOptions}
      disclosureValue="other"
      onChange={(value) => {
        if (value === "other" && newType === "other") {
          const picker = typeGroupRef.current?.querySelector(".today-injury-other");
          (picker?.querySelector<HTMLButtonElement>('[aria-pressed="true"]')
            ?? picker?.querySelector<HTMLButtonElement>("button"))?.focus();
          return;
        }
        setNewType(value);
        if (value !== "other") {
          setNewOtherType("");
          finishTypeChange();
        }
        setAddMissing((current) => (current === "type" ? null : current));
      }}
      columns={2}
      required={!editingFlagId || !newType}
      invalid={addMissing === "type"}
    />
    {newType === "other" ? <TodayOtherTypePicker area={newArea.trim()} region={newRegion} value={newOtherType}
      onChange={value => { setNewOtherType(value); if (value) finishTypeChange(); }}
      onDescribe={() => { setNewOtherType(""); setNotesOpen(true); finishTypeChange(); }} /> : null}
  </>;

  return (
    <section id="today-injury" className="today-card today-injury-card" data-empty={nothingFlagged || undefined}
      aria-labelledby="today-injury-heading">
      {/* Nothing flagged: the card is one plain row that opens the report.
          Plain words on purpose: no one should wonder whether theirs counts. */}
      {nothingFlagged ? null : (
        <div className="today-card-head">
          <div>
            <h2 id="today-injury-heading">Injuries</h2>
          </div>
        </div>
      )}
      {/* Omit only a duplicate single-injury summary. Unclear or different
          effective restrictions must remain visible above the individual report. */}
      {effectiveClearance && (openInjuries.length !== 1 || effectiveClearance.requires_update ||
        !openInjuries[0].episode_id ||
        effectiveClearance.limited_by.some((item) => item.injury_id !== openInjuries[0].id) ||
        [...effectiveClearance.scopes].sort().join(",") !==
          [...(openInjuries[0].clinician_clearance?.scopes ?? [])].sort().join(",")) ?
        <EffectiveClinicianClearanceStatus clearance={effectiveClearance} /> : null}
      {openInjuries.length ? (
        <>
          <ul className="today-injury-list">
            {openInjuries.map((injury) => {
              const injuryLabel = getInjuryLabel(injury);
              const injuryType = getInjuryType(injury);
              const iconType = displayedInjuryType(injury, injuryLabel, injuryType);
              const typeIcon = <InjuryTypeIcon type={iconType} />;
              const impact = readInjuryImpact(injury.description ?? "");
              const impactLabel = impact?.label ?? `${injury.severity} symptoms`;
              const surfaceGuidance = getSurfaceGuidance(injury);
              const isSurface = Boolean(injury.surface_class && injury.surface_class !== "non_surface")
                || injury.rehab_decision?.outcome === "wound_care";
              const decision = injury.rehab_decision;
              const schedule = decision?.schedule;
              const stage = isSurface ? null : rehabStageLabel(decision, true);
              const clearance = injuryClearanceLabel(injury.clinician_clearance);
              const subtitle = [stage, clearance].filter(Boolean).join(" · ");
              const saved = checkins[checkinKey(injury)];
              const isPending = pendingFlagId === injury.id;
              const isLocked = isAdding || pendingFlagId !== null;
              const detailsOpen = detailsId === injury.id;
              const surfaceFollowUp = surfaceFollowUpId === injury.id;
              const delayed = delayedPrompts.filter(prompt => prompt.injury_id === injury.id
                && prompt.injury_episode_id === injury.episode_id);
              const rehabResponses = saved?.rehabResponses ?? {};
              const retryExposures = delayed.filter(prompt => rehabResponses[prompt.exposure_id]).map(prompt => prompt.exposure_id);
              const newDelayedPrompt = delayed.some(prompt => !Object.hasOwn(rehabResponses, prompt.exposure_id));
              const rehabReserved = rehabReservedBySession(injury);
              const rehabCompleted = schedule?.state === "already_completed" && !rehabReserved;
              // Only restore completion from history when the logged rehab has
              // a matching explicit response. A check-in before rehab can’t close it.
              const latestEntry = decision?.recent_log?.[0];
              const latestRehab = decision?.recent_log?.find(entry => entry.kind === "rehab");
              const persistedLabel = rehabCompleted && latestEntry?.kind === "checkin" && latestEntry.date === trainingDay
                && latestRehab?.date === trainingDay && latestRehab.felt === latestEntry.label ? latestEntry.label : null;
              const selectedLabel = INJURY_STATUS_ACTIONS.find(action => action.value === saved?.status)?.label ?? persistedLabel;
              const nextRehabDay = schedule?.next_due_day && schedule.next_due_day > trainingDay ? schedule.next_due_day : null;
              const rehabTarget = rehabTargets[injury.id];
              const rehabAction = !isSurface && decision?.outcome === "prescribed_rehab" && rehabTarget
                ? schedule?.state === "due" ? "Start rehab" : rehabReserved ? "Continue rehab" : null
                : null;
              const showDailyResponse = !retryExposures.length &&
                (surfaceFollowUp || newDelayedPrompt || (rehabCompleted && !saved?.rehabCompleted && !persistedLabel));
              const hasAction = Boolean(rehabAction || showDailyResponse || retryExposures.length);
              const showCare = !isSurface && decision && (decision.outcome !== "prescribed_rehab"
                || schedule?.state === "held" || schedule?.state === "deferred" || schedule?.state === "unsupported"
                || (schedule?.state === "due" && !rehabTarget) || (rehabReserved && !rehabTarget));
              const safetyHold = !isSurface && decision ? rehabSafetyHold(decision) : null;
              const detailsLabel = `Injury details for ${injuryLabel}`;
              const savedStatus = selectedLabel ? `Check-in saved · ${selectedLabel}` : null;
              const summaryDescriptionId = `${injury.id}-summary-description`;
              const responseControls = <>
                <div className="today-injury-update-head">
                  <p className="today-field-label today-injury-status-label">{newDelayedPrompt
                    ? "How’s your injury after yesterday’s rehab?" : detailsOpen ? "Update injury" : "How’s your injury?"}</p>
                </div>
                {detailsOpen ? <DiscoveryHint id="today-injury-daily-update" text="Tap Better, Same or Worse each day. Your answers move your rehab on." /> : null}
                <div className="today-segment-row today-injury-status-row" role="group" aria-label={`Update ${injuryLabel}`}>
                  {INJURY_STATUS_ACTIONS.map(action => {
                    const awaiting = surfaceFollowUp && action.value === surfaceFollowUpStatus;
                    const selected = saved?.status === action.value;
                    return <button key={action.value} type="button"
                      className={`today-segment${selected ? " today-segment-active" : ""}${awaiting ? " today-segment-pending" : ""}`}
                      disabled={isLocked} aria-pressed={selected}
                      aria-describedby={awaiting ? `${injury.id}-pending-hint` : undefined}
                      data-awaiting-confirmation={awaiting || undefined}
                      onClick={() => handleInjuryAction(injury, action.value)}>{action.label}</button>;
                  })}
                </div>
                {surfaceFollowUp ? <p id={`${injury.id}-pending-hint`} className="today-injury-pending-hint">
                  Not saved yet. Confirm below.
                </p> : null}
                <Collapse show={surfaceFollowUpId === injury.id}>
                  {surfaceFollowUpId === injury.id ? (
                    <div
                      className="today-injury-surface-followup"
                      data-mode={surfaceFollowUpMode}
                      role="group"
                      aria-label={
                        isSurfaceRecheck
                          ? `Recheck the ${getInjuryLabel(injury)}`
                          : isSurfaceInitial
                            ? `Skin check for the ${getInjuryLabel(injury)}`
                            : `How is the ${getInjuryLabel(injury)} worse?`
                      }
                    >
                      <div className="today-injury-followup-head">
                        <p className="today-injury-followup-eyebrow">
                          {isSurfaceRecheck ? "Skin recheck" : "Skin check"}
                        </p>
                        <p className="today-injury-confirm-text">
                          {isSurfaceRecheck
                            ? "Quick recheck so we can lift what no longer applies."
                            : isSurfaceInitial
                              ? "Quick check so we protect the right thing from the start."
                              : "Quick check so we only change what we need to."}
                        </p>
                      </div>
                      <SegmentGroup
                        label={isSurfaceRecheck ? "Is the skin closed now?" : "Is it open or burst?"}
                        value={surfaceAnswers.skin_integrity}
                        options={SKIN_INTEGRITY_OPTIONS}
                        onChange={(value) =>
                          setSurfaceAnswers((current) => ({ ...current, skin_integrity: value }))
                        }
                      />
                      <SegmentGroup
                        label="Bleeding or weeping?"
                        value={surfaceAnswers.bleed}
                        options={BLEED_OPTIONS}
                        onChange={(value) => setSurfaceAnswers((current) => ({ ...current, bleed: value }))}
                        columns={2}
                      />
                      {/* Multi-select and the longest list here: it folds to one
                          row reading its answer, so "None" reads as answered. It
                          opens on load when a sign is already recorded. */}
                      <details key={injury.id} className="today-field-group today-injury-signs" open={surfaceSignsOpen}>
                        <summary className="today-field-label">
                          Any infection signs?{" "}
                          <span className="today-field-hint" aria-live="polite">
                            {surfaceAnswers.infection_signs.length
                              ? `${surfaceAnswers.infection_signs.length} selected`
                              : "None"}
                          </span>
                        </summary>
                        <p className="today-field-hint">Tap any that apply.</p>
                        {/* One per row: these labels are the longest in the panel
                            and will not share a line on a phone without being
                            broken across two. */}
                        <div className="today-segment-row today-segment-row-list">
                          {INFECTION_SIGN_OPTIONS.map((option) => {
                            const checked = surfaceAnswers.infection_signs.includes(option.value);
                            return (
                              <button
                                key={option.value}
                                type="button"
                                className={`today-segment today-segment-multi${
                                  checked ? " today-segment-active" : ""
                                }`}
                                aria-pressed={checked}
                                onClick={() => toggleInfectionSign(option.value)}
                              >
                                {option.label}
                              </button>
                            );
                          })}
                        </div>
                      </details>
                      <SegmentGroup
                        label="Can it stay covered?"
                        value={surfaceAnswers.coverable}
                        options={COVERABLE_OPTIONS}
                        onChange={(value) =>
                          setSurfaceAnswers((current) => ({ ...current, coverable: value }))
                        }
                      />
                      <SegmentGroup
                        label={
                          isSurfaceRecheck
                            ? "Is rubbing or contact still the problem?"
                            : "Is rubbing or contact the problem?"
                        }
                        value={surfaceAnswers.friction_or_contact_problem}
                        options={FRICTION_OPTIONS}
                        onChange={(value) =>
                          setSurfaceAnswers((current) => ({
                            ...current,
                            friction_or_contact_problem: value,
                          }))
                        }
                      />
                      <div className="today-injury-confirm-actions today-injury-followup-actions">
                        <button
                          type="button"
                          className="today-injury-confirm-yes"
                          disabled={pendingFlagId !== null}
                          onClick={() => void submitSurfaceFollowUp(injury.id)}
                        >
                          {isPending ? "Saving..." : "Save update"}
                        </button>
                        <button
                          type="button"
                          className="today-injury-confirm-cancel"
                          disabled={pendingFlagId !== null}
                          onClick={() => setSurfaceFollowUpId(null)}
                        >
                          Cancel
                        </button>
                      </div>
                    </div>
                  ) : null}
                </Collapse>
              </>;
              const retryResponse = retryExposures.length ? <button type="button" className="injury-detail-link injury-rehab-retry"
                disabled={isLocked} onClick={() => void retryRehabResponses(injury, retryExposures)}>
                {isPending ? "Saving…" : "Retry rehab response"} <InjuryChevron />
              </button> : null;

              return (
                <li key={injury.id} className="today-injury-item" data-severity={injury.severity}>
                  <button type="button" className="today-injury-summary-row" aria-label={detailsLabel}
                    aria-describedby={subtitle || savedStatus ? summaryDescriptionId : undefined}
                    aria-haspopup="dialog" onClick={() => { setDetailsCovered(false); setDetailsId(injury.id); }}>
                    <InjuryRegionIcon injury={injury} />
                    <span className="today-injury-summary-text">
                      <strong>{injuryLabel}</strong>
                      <span className="today-injury-summary-description" id={summaryDescriptionId}>
                        {subtitle ? <span>{subtitle}</span> : null}
                        {savedStatus ? <span role="status">{savedStatus}</span> : null}
                      </span>
                    </span>
                    <InjuryChevron />
                  </button>
                  {surfaceGuidance && todaySafetyNoticeInjuryId !== injury.id ? (
                    <div className="today-injury-guidance" data-tone={surfaceGuidance.tone} role="note">
                      <span>{surfaceGuidance.label}</span><p>{surfaceGuidance.message}</p>
                    </div>
                  ) : null}
                  {showCare ? <InjuryCareStatus rehabTarget={rehabTarget} injury={injury} token={token} onRefresh={onRefresh}
                    compact /> : null}
                  {safetyHold ? <p className="today-injury-hold injury-safety-reason" role="note">{safetyHold}</p> : null}
                  {hasAction ? <div className="today-injury-controls">
                    {stage ? <RehabStageMeter decision={decision} compact /> : null}
                    {rehabAction ? <button type="button" className="injury-rehab-action" aria-haspopup="dialog"
                      onClick={() => openPrescribedRehab(rehabTarget)}>
                      <strong>{rehabAction}</strong><InjuryChevron />
                    </button> : null}
                    {rehabCompleted ? <p className="today-injury-rehab-completed"><span aria-hidden="true">✓ </span>Rehab completed</p> : null}
                    {showDailyResponse && !detailsOpen ? responseControls : null}
                    {!detailsOpen ? retryResponse : null}
                    <button type="button" className="injury-detail-link today-injury-detail-trigger" aria-haspopup="dialog" aria-label="Injury details"
                      aria-describedby={nextRehabDay ? `${injury.id}-next-rehab` : undefined}
                      onClick={() => { setDetailsCovered(false); setDetailsId(injury.id); }}>
                      <span>Injury details
                        {nextRehabDay ? <small id={`${injury.id}-next-rehab`}>Next rehab · {formatNextDay(nextRehabDay)}</small> : null}
                      </span><InjuryChevron />
                    </button>
                  </div> : null}
                  {detailsOpen ? <InjuryDetailSheet title="Injury details" inactive={detailsCovered || isAddFormOpen || confirmingClearId === injury.id}
                    busy={isPending} onClose={() => { setDetailsId(null); if (surfaceFollowUp) setSurfaceFollowUpId(null); }}>
                    <div className="injury-sheet-body today-injury-details">
                      <div>
                        <p className="injury-sheet-lead"><RegionThumbnail area={injury.body_area} location={injury.canonical_location ?? injury.body_region} laterality={injury.side} />{typeIcon}{injuryLabel}</p>
                        <p className="muted">{[injury.status === "monitoring" ? "Monitoring" : "Tracking", impactLabel].filter(Boolean).join(" · ")}</p>
                        {injury.impact_rise ? <p className="injury-impact-rise" role="note">{injuryImpactRiseText(injury.impact_rise)}</p> : null}
                        {!hasAction && nextRehabDay && !showCare
                          ? <p className="muted">Next rehab · {formatNextDay(nextRehabDay)}</p> : null}
                      </div>
                      {decision?.prescription?.sources?.length ? <details className="injury-guidance-sources">
                        <summary>Guidance sources</summary>
                        {decision.prescription.sources.map((source, index) => <a key={source} href={source}
                          target="_blank" rel="noopener noreferrer">Routine guidance{index ? ` ${index + 1}` : ""}</a>)}
                      </details> : null}
                      {stage && decision ? <>
                        <RehabStageMeter decision={decision} />
                        <RehabProgressStatus decision={decision} summaryVisible onOpenChange={setDetailsCovered} />
                      </> : null}
                      <InjuryClearance key={injury.episode_id} injury={injury} token={token} onRefresh={onRefresh}
                        onOpenChange={setDetailsCovered} />
                      {retryResponse}
                      {responseControls}
                      <button type="button" className="injury-detail-link today-injury-edit" disabled={isLocked}
                        onClick={() => {
                          setEditingFlagId(injury.id); setNewArea(injury.body_area);
                          setNewRegion(injury.canonical_location ?? injury.body_region ?? "");
                          setNewLaterality(injury.side ?? null);
                          setBodyMapSide(injuryOpeningView(injury.body_area, injury.canonical_location ?? injury.body_region, injury.side));
                          const impact = readInjuryImpact(injury.description ?? "");
                          setNewImpact(impact?.value ?? "");
                          setAchillesSite(readAchillesSite(injury.description ?? ""));
                          setElbowSite(readElbowSite(injury.description ?? ""));
                          setShoulderScope(readShoulderScope(injury.description ?? ""));
                          const description = stripShoulderScope(stripAnkleScope(stripElbowSite(stripAchillesSite(writeInjuryImpact(injury.description ?? "", "")))));
                          const otherType = readTodayOtherInjuryType(description);
                          const type = otherType ? undefined : TODAY_INJURY_TYPE_OPTIONS.find((option) => option.value !== "other" && new RegExp(`\\b${option.value}\\b`, "i").test(description));
                          const typeWord = otherType ? TODAY_OTHER_INJURY_TYPES[otherType].word : type?.value;
                          setNewType(type?.value ?? "other");
                          setNewOtherType(otherType);
                          setNewDetail(typeWord ? description.replace(new RegExp(`^${typeWord}\\.?\\s*`, "i"), "") : description);
                          setNewZone(""); setBodyMapVisible(false); setManualArea(false); setNotesOpen(false); setAddMissing(null);
                          setIsAddFormOpen(true);
                        }}>Edit injury <InjuryChevron /></button>
                      {injury.resolve_suggested ? <p className="injury-resolve-suggestion" role="note">
                        You’ve said it’s better three times running. If it’s settled, mark it resolved.</p> : null}
                      <button type="button" className="injury-detail-link injury-resolve-link" disabled={isLocked}
                        aria-haspopup="dialog" onClick={() => handleInjuryAction(injury, "resolved")}>Mark resolved</button>
                    </div>
                  </InjuryDetailSheet> : null}
                  {detailsOpen && confirmingClearId === injury.id ? (
                    <InjuryDetailSheet title={`Resolve ${injuryLabel}?`} busy={isPending} confirmation
                      onClose={() => setConfirmingClearId(null)}>
                      <div className="injury-sheet-body">
                        <p>This injury will be removed from today’s tracking.</p>
                        <div className="today-injury-confirm-actions">
                          <button type="button" className="today-injury-confirm-cancel" disabled={isLocked}
                            onClick={() => setConfirmingClearId(null)}>Cancel</button>
                          <button type="button" className="today-injury-confirm-yes" disabled={isLocked}
                            onClick={() => void confirmClear(injury.id)}>{isPending ? "Resolving…" : "Yes, resolve"}</button>
                        </div>
                      </div>
                    </InjuryDetailSheet>
                  ) : null}
                </li>
              );
            })}
          </ul>
        </>
      ) : null}

      {/* Adding or editing opens its own sheet, so the body map gets the full
          width and Today never turns into a long form. */}
      <button
        type="button"
        className={nothingFlagged ? "today-injury-add-trigger" : "today-risk-more today-injury-add-trigger"}
        aria-haspopup="dialog"
        ref={addTriggerRef}
        onClick={() => {
          if (editingFlagId) { clearBodyMapSelection(); setEditingFlagId(null); }
          setIsAddFormOpen(true);
        }}
      >
        {nothingFlagged ? (
          <span className="today-injury-add-copy">
            <strong id="today-injury-heading">Report pain or injury</strong>
            <span className="muted">Nothing flagged right now.</span>
          </span>
        ) : <span>+ {openInjuries.length ? "Add another injury" : "Add injury"}</span>}
        <span className="today-injury-add-chevron" aria-hidden="true" />
      </button>

      {isAddFormOpen ? (
        <InjuryDetailSheet
          title={selectingLocation ? "Where is the injury?" : editingFlagId ? "Edit injury" : openInjuries.length ? "Add another injury" : "Add injury"}
          busy={isAdding}
          onClose={() => {
            // An abandoned edit must not leave its answers behind for the next add.
            clearBodyMapSelection(); setEditingFlagId(null);
            setIsAddFormOpen(false);
          }}
          panelClassName={`today-injury-add-sheet${selectingLocation && !manualArea ? " today-injury-map-screen" : ""}`}
        >
        <form
          id={addFormId}
          ref={addFormRef}
          className="today-injury-add"
          data-editing={Boolean(editingFlagId) || undefined}
          onSubmit={addInjury}
        >
          {selectingLocation || !editingFlagId ? <>
            {!selectingLocation && <p className="today-injury-step">2. Describe the injury</p>}
            <p className="injury-entry-help">{selectingLocation
              ? "Select the affected area."
              : "Choose the type you know, then say how it affects training today."}</p>
          </> : null}
            <div ref={mapRef} hidden={!selectingLocation || manualArea}>
              <BodyMap side={bodyMapSide} selections={newInjurySelections} showRegionSearch
                onZoneSelect={selectBodyMapZone} onSideChange={setBodyMapSide} />
            </div>
          {selectingLocation && (
            <button type="button" className="injury-area-mode-button" aria-expanded={manualArea}
              onClick={() => { if (!manualArea) setManualText(newArea); setManualArea(!manualArea); }}>
              {manualArea ? "Use the body map" : "Enter manually"}
            </button>
          )}
          {!selectingLocation ? (
            <div className="today-injury-selection" aria-live="polite">
              <RegionThumbnail area={newArea} zone={newZone || undefined} location={newRegion || undefined} laterality={newLaterality} /><strong>{newArea.trim()}</strong>
              <button type="button" onClick={() => setBodyMapVisible(true)} disabled={isAdding}>Change</button>
            </div>
          ) : null}
          {selectingLocation ? <>
          {manualArea ? <div className="field">
            <label htmlFor="today-injury-area">
              Affected area
              <span className="today-field-required">Required</span>
            </label>
            <input
              id="today-injury-area"
              ref={areaInputRef}
              value={manualText}
              spellCheck
              placeholder="e.g. left shoulder"
              aria-invalid={addMissing === "area" || undefined}
              aria-describedby={addMissing === "area" ? addErrorId : undefined}
              onKeyDown={event => {
                if (event.key !== "Enter" || event.nativeEvent.isComposing) return;
                event.preventDefault();
                areaLookupRef.current?.click();
              }}
              onChange={(event) => {
                const raw = event.target.value;
                const value = limitInjuryEntryText(raw);
                setAreaLimited(value !== raw);
                setManualText(value);
                if (value.trim()) setAddMissing((current) => (current === "area" ? null : current));
              }}
            />
            <small
              className="today-injury-limit-hint"
              data-limit-hit={areaLimited}
              aria-live="polite"
            >
              {areaLimited
                ? `${TODAY_INJURY_MAX_WORDS}-word limit. Extra removed`
                : `Up to ${TODAY_INJURY_MAX_WORDS} words`}
            </small>
            {healthConsentGranted ? <InjuryNoteLookup token={token} text={manualText} buttonRef={areaLookupRef} onKeep={confirmManualArea} onArea={(area, match, note) => {
              if (note.toLowerCase() !== area.toLowerCase()) {
                const combined = [note, newDetail].filter(Boolean).join(". ");
                const limited = limitInjuryEntryText(combined);
                setNewDetail(limited);
                setDetailLimited(limited !== combined);
                if (match.injury_type || limited !== combined) setNotesOpen(true);
              }
              if (!newType && match.injury_type) {
                const type = recognizedTodayInjuryType(match.injury_type);
                const primary = TODAY_INJURY_TYPE_OPTIONS.find(option => option.value === type);
                if (primary) setNewType(primary.value);
                else if (type && Object.hasOwn(TODAY_OTHER_INJURY_TYPES, type)) {
                  setNewType("other");
                  setNewOtherType(type as TodayOtherInjuryType);
                }
              }
              const zone = recognizedBodyMapZone(area, match.location, match.side);
              if (zone) {
                selectBodyMapZone(zone[0], zone[1].label, area);
                setNewRegion(match.location);
                setBodyMapSide(injuryOpeningView(zone[1].label));
              } else {
                setNewArea(area);
                setNewRegion(match.location);
                setNewLaterality(match.side);
                setBodyMapSide(injuryOpeningView(area, match.location, match.side));
                setNewZone("");
                setAreaLimited(false);
                setManualArea(false);
                setBodyMapVisible(!area);
                setAddMissing(null);
              }
            }} /> : <button type="button" className="gi-notes-toggle" disabled={!manualText.trim()}
              onClick={confirmManualArea}>Keep my wording</button>}
          </div> : null}
          {newArea.trim() && !manualArea ? <button type="button" className="today-tool-link"
            onClick={() => { setManualArea(false); setBodyMapVisible(false); }}>Keep {newArea.trim()}</button> : null}
          </> : null}
          {!selectingLocation ? <>
          <div ref={typeGroupRef} className="today-injury-type-group" tabIndex={-1} role="group" aria-label="Describe the injury">
            {editingFlagId ? (
              <details className="today-injury-edit-type" open={addMissing === "type" || undefined}>
                <summary>
                  <span>Type · {newOtherType || newType ? <InjuryTypeIcon type={newOtherType || newType || "other"} /> : null}
                    <strong>{selectedTypeLabel}</strong></span>
                  <span className="muted">Change</span>
                </summary>
                {typePicker}
              </details>
            ) : typePicker}
            {newOtherType && TODAY_OTHER_INJURY_TYPES[newOtherType].serious ? (
              <p className="today-injury-other-warning" role="status">Get this checked by a clinician before training.</p>
            ) : null}
          </div>
          {/achilles/i.test(newRegion || newArea) ? <div className="field">
            <label htmlFor="today-achilles-site">Where is the Achilles problem?</label>
            <select id="today-achilles-site" value={achillesSite} onChange={event => setAchillesSite(event.target.value as AchillesSite)}>
              <option value="unknown">Not sure</option>
              <option value="midportion">Above the heel</option>
              <option value="insertional">Where the tendon meets the heel</option>
            </select>
          </div> : null}
          {/elbow/i.test(newRegion || newArea) && newOtherType === "tendonitis" ? <SegmentGroup
            label="Where is the elbow problem?"
            value={elbowSite}
            options={[{ value: "lateral", label: "Outside of elbow" }, { value: "other", label: "Elsewhere" }, { value: "unknown", label: "Not sure" }]}
            onChange={value => setElbowSite(value as ElbowSite)}
          /> : null}
          {/shoulder/i.test(newRegion || newArea) && newOtherType === "tendonitis" ? <SegmentGroup
            label="What did your clinician say about your shoulder?"
            value={shoulderScope}
            options={[{ value: "nontraumatic_cuff", label: "Rotator cuff irritation without a tear or sudden injury" }, { value: "other", label: "Another problem" }, { value: "unknown", label: "Not sure" }]}
            onChange={value => setShoulderScope(value as ShoulderScope)}
          /> : null}
          <div ref={impactGroupRef} className="injury-impact-input">
            <p className="today-field-label">Impact on training{!editingFlagId || !newImpact
              ? <span className="today-field-required">Required</span> : null}</p>
            {!editingFlagId ? <p className="injury-entry-help">How much it limits you today, not a medical diagnosis.</p> : null}
            <LevelSlider ariaLabel="Impact on training" invalid={addMissing === "impact"}
              labels={["Not limiting me", "Limiting me", "Can’t train normally"]}
              value={INJURY_IMPACT_OPTIONS.find(option => option.value === newImpact)?.guidedSeverity ?? null}
              onChange={level => {
                setNewImpact(INJURY_IMPACT_OPTIONS.find(option => option.guidedSeverity === level)!.value);
                setAddMissing(current => current === "impact" ? null : current);
              }} />
          </div>
          <button type="button" className="gi-notes-toggle injury-optional-note" aria-expanded={notesOpen} onClick={() => setNotesOpen((current) => !current)}>
            {notesOpen ? "Hide optional note" : "+ Add note (optional)"}
          </button>
          {notesOpen ? (
          <div className="field today-injury-detail">
            <label htmlFor="today-injury-detail">Note (optional)</label>
            <input
              id="today-injury-detail"
              value={newDetail}
              spellCheck
              placeholder="e.g. worse when sprinting"
              onChange={(event) => {
                const raw = event.target.value;
                setDetailLimited(isInjuryEntryLimited(raw));
                setNewDetail(limitInjuryEntryText(raw));
              }}
            />
            <small
              className="today-injury-limit-hint"
              data-limit-hit={detailLimited}
              aria-live="polite"
            >
              {detailLimited
                ? `${TODAY_INJURY_MAX_WORDS}-word limit. Extra removed`
                : `Up to ${TODAY_INJURY_MAX_WORDS} words`}
            </small>
            {healthConsentGranted && <InjuryNoteLookup token={token} text={newDetail} />}
          </div>
          ) : null}
          </> : null}
          {addMissing ? (
            <p id={addErrorId} className="today-inline-error" role="alert">
              {addMissing === "area"
                ? "Say where it is first. Tap an area or enter it manually."
                : addMissing === "impact" ? "Choose how much it is affecting your training."
                : "Pick a type first. If none of these fit, tap “Other”."}
            </p>
          ) : null}
          {/* Deliberately not disabled on an incomplete form. A disabled submit is
              the reason a missing type read as the app being broken: the only
              feedback was a button that would not respond. Let the tap land, then
              name what is missing. */}
          {!selectingLocation ? <button type="submit" className="cta today-injury-save" disabled={isAdding}>
            {isAdding ? "Saving..." : editingFlagId ? "Save update" : "Save injury"}
          </button> : null}
        </form>
        </InjuryDetailSheet>
      ) : null}
    </section>
  );
}

function TodayOtherTypePicker({ area, region, value, onChange, onDescribe }: {
  area: string;
  region: string;
  value: TodayOtherInjuryType | "";
  onChange: (value: TodayOtherInjuryType | "") => void;
  onDescribe: () => void;
}) {
  const { suggested, skin } = getTodayOtherInjuryTypes(region || area);
  const remaining = (Object.keys(TODAY_OTHER_INJURY_TYPES) as TodayOtherInjuryType[])
    .filter(type => !suggested.includes(type) && !skin.includes(type));
  if (value && remaining.includes(value)) suggested.unshift(value);
  const chip = (type: TodayOtherInjuryType) => (
    <button key={type} type="button" className={`gi-chip${value === type ? " gi-chip-selected" : ""}`}
      aria-pressed={value === type} onClick={() => onChange(value === type ? "" : type)}>
      <InjuryTypeIcon type={type} />
      {TODAY_OTHER_INJURY_TYPES[type].label}
    </button>
  );
  return (
    <div className="today-injury-other" role="group" aria-label="More specific type">
      <p className="today-injury-other-label">{area ? `Common for ${area.toLowerCase()}` : "More types"}</p>
      <div className="gi-type-grid">{suggested.map(chip)}</div>
      <p className="today-injury-other-label">Skin</p>
      <div className="gi-type-grid">{skin.map(chip)}</div>
      {remaining.some(type => type !== value) && <details>
        <summary>More types</summary>
        <div className="gi-type-grid">{remaining.filter(type => type !== value).map(chip)}</div>
      </details>}
      <button type="button" className="gi-text-link today-injury-other-describe" onClick={onDescribe}>
        Something else? Describe it in a note
      </button>
    </div>
  );
}
