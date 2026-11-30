import test from "node:test";
import assert from "node:assert/strict";
import { act } from "react";
import { createRoot } from "react-dom/client";
import { renderToStaticMarkup } from "react-dom/server";
import { window as domWindow } from "../test-dom";
import { SkinCareRoutine } from "./skin-care-routine";
import type { InjuryFlagRecord, TodaySurfaceCareRoutine } from "@/lib/types";

const injury = (id: string, label: string, area: string, location: string, type: string): InjuryFlagRecord => ({
  id, athlete_id: "athlete-1", source: "checkin", body_area: area, canonical_location: location, side: area.startsWith("Left") ? "left" : "right",
  label, description: `${area}: ${type}`, display_injury_type: type,
  severity: "mild", status: "open", surface_class: "stable_surface", created_at: "", updated_at: "",
});
const injuries = [injury("blister-1", "Right heel blister", "Right heel", "heel", "blister"),
  injury("cut-1", "Left eyebrow cut", "Left eyebrow", "eyebrow", "cut")];
// Shaped as the backend sends it (api/contracts/command_view.py _surface_care_routine).
const routine = (items: TodaySurfaceCareRoutine["items"]): TodaySurfaceCareRoutine => ({
  status: items[0].status, items,
  daily_care: [{ key: "clean", label: "Clean", text: "Rinse gently" }, { key: "cover", label: "Cover", text: "Cover each one" },
    { key: "protect", label: "Protect", text: "Avoid friction" }],
  training_precautions: ["Left eyebrow cut: no contact until the skin is closed and can be covered.", "Right heel blister: cover it before every session."],
  contact_rule: "Covering it does not clear contact; clinician and contact restrictions still apply.",
  watch_for: ["Spreading redness", "Heat or swelling", "Pus or fever", "Worsening pain"],
  get_help: ["Seek medical help for signs of infection, worsening pain or swelling.", "If it is very painful or keeps coming back."],
  urgent_help: "Get urgent help for uncontrolled bleeding.",
});
const cut = { injury_id: "cut-1", label: "Left eyebrow cut", injury_type: "cut", code: "skin_no_contact" as const, status: "No contact",
  stop_rule: "Stop if it reopens or bleeds." };
const blister = { injury_id: "blister-1", label: "Right heel blister", injury_type: "blister", code: "skin_care" as const, status: "Daily care",
  stop_rule: "Don't burst it or remove its skin." };

test("one skin injury is one compact row: title, area, status", () => {
  const html = renderToStaticMarkup(<SkinCareRoutine care={routine([blister])} injuries={injuries} />);
  const body = new domWindow.DOMParser().parseFromString(html, "text/html").body;
  assert.equal(body.querySelectorAll(".ex-row").length, 1);
  assert.equal(body.querySelector(".ex-row-title")?.textContent, "Skin Care Routine");
  assert.equal(body.querySelector(".ex-row-meta")?.textContent, "Right heel blister · Daily care");
  assert.ok(body.querySelector(".injury-chevron"), "a separate screen opens behind a right chevron");
  assert.doesNotMatch(body.textContent ?? "", /burst/);
});

test("several skin injuries share one entry, strongest status first", () => {
  const html = renderToStaticMarkup(<SkinCareRoutine care={routine([cut, blister])} injuries={injuries} />);
  const body = new domWindow.DOMParser().parseFromString(html, "text/html").body;
  assert.equal(body.querySelectorAll(".ex-row").length, 1);
  assert.equal(body.querySelector(".ex-row-meta")?.textContent, "2 skin injuries · No contact");
});

test("no active skin injury, or a resolved one, renders nothing", () => {
  assert.equal(renderToStaticMarkup(<SkinCareRoutine care={null} injuries={injuries} />), "");
  assert.equal(renderToStaticMarkup(<SkinCareRoutine care={undefined} injuries={[]} />), "");
});

test("the full screen follows daily care, injuries, precautions, warning signs, help", async () => {
  const container = domWindow.document.createElement("div");
  domWindow.document.body.append(container);
  const root = createRoot(container);
  await act(async () => root.render(<SkinCareRoutine care={routine([cut, blister])} injuries={injuries} />));
  await act(async () => container.querySelector<HTMLButtonElement>(".ex-row-toggle")!.click());
  const dialog = domWindow.document.querySelector('[role="dialog"][data-variant="screen"]');
  assert.ok(dialog);
  const text = dialog.textContent ?? "";
  assert.match(text, /Clean.*Cover.*Protect.*Your injuries.*Training precautions.*Watch for.*Get it checked/);
  assert.match(text, /Left eyebrow cut.*No contact.*reopens/);
  assert.match(text, /Right heel blister.*Daily care.*Don't burst/);
  // Each idea is said once: no instruction repeats across sections.
  assert.equal((text.match(/rubbing/gi) ?? []).length, 0);
  assert.equal((text.match(/no contact until/gi) ?? []).length, 1);
  // The same region + type badge as the Injuries card, not a generic figure.
  const badges = dialog.querySelectorAll(".today-injury-summary-icon");
  assert.equal(badges.length, 2);
  for (const badge of badges) {
    assert.ok(badge.querySelector(".anatomy-highlight"), "region is highlighted");
    assert.ok(badge.querySelector(".today-injury-type-icon"), "type icon is shown");
  }
  assert.ok(dialog.querySelector('[data-step="clean"] .skin-care-step-icon'));
  await act(async () => root.unmount());
  container.remove();
});
