import test from "node:test";
import assert from "node:assert/strict";
import { act } from "react";
import { createRoot } from "react-dom/client";
import { renderToStaticMarkup } from "react-dom/server";
import { window as domWindow } from "../test-dom";
import { SkinCareRoutine } from "./skin-care-routine";
import type { InjuryFlagRecord, TodayPrimarySafetyNotice } from "@/lib/types";

const injury = (id: string, label: string): InjuryFlagRecord => ({
  id, athlete_id: "athlete-1", source: "checkin", body_area: label, label, description: label,
  severity: "mild", status: "open", surface_class: "stable_surface", created_at: "", updated_at: "",
});
const graze: TodayPrimarySafetyNotice = { code: "skin_care", injury_id: "graze-1", chip: "SKIN CARE",
  title: "Skin care active", action: "Keep the left elbow graze clean and covered.",
  detail: "Stop if it opens, reopens, bleeds, or rubs.", tone: "amber" };
const cut: TodayPrimarySafetyNotice = { code: "skin_no_contact", injury_id: "cut-1", chip: "SKIN CARE",
  title: "Contact restriction", action: "Keep contact off the left eyebrow cut until the skin is closed and coverable.",
  detail: "Keep it clean and covered while it heals.", tone: "amber" };
const injuries = [injury("graze-1", "Left elbow graze"), injury("cut-1", "Left eyebrow cut")];

test("one skin injury is one compact row: title, area, status", () => {
  const html = renderToStaticMarkup(<SkinCareRoutine care={[graze]} note="Precautions." injuries={injuries} />);
  const body = new domWindow.DOMParser().parseFromString(html, "text/html").body;
  assert.equal(body.querySelectorAll(".ex-row").length, 1);
  assert.equal(body.querySelector(".ex-row-title")?.textContent, "Skin Care Routine");
  assert.equal(body.querySelector(".ex-row-meta")?.textContent, "Left elbow graze · Daily care");
  // The guidance lives behind the tap, not on the row.
  assert.doesNotMatch(body.textContent ?? "", /clean and covered/);
});

test("several skin injuries share one entry, strongest status first", () => {
  const html = renderToStaticMarkup(<SkinCareRoutine care={[cut, graze]} note="" injuries={injuries} />);
  const body = new domWindow.DOMParser().parseFromString(html, "text/html").body;
  assert.equal(body.querySelectorAll(".ex-row").length, 1);
  assert.equal(body.querySelector(".ex-row-meta")?.textContent, "2 skin injuries · No contact");
});

test("no active skin injury, or a resolved one, renders nothing", () => {
  assert.equal(renderToStaticMarkup(<SkinCareRoutine care={[]} note="" injuries={injuries} />), "");
  assert.equal(renderToStaticMarkup(<SkinCareRoutine care={undefined} note={undefined} injuries={[]} />), "");
});

test("the row opens a full screen with each injury's guidance and the precautions", async () => {
  const container = domWindow.document.createElement("div");
  domWindow.document.body.append(container);
  const root = createRoot(container);
  await act(async () => root.render(<SkinCareRoutine care={[cut, graze]} note="Do not burst blisters." injuries={injuries} />));
  await act(async () => container.querySelector<HTMLButtonElement>(".ex-row-toggle")!.click());
  const dialog = domWindow.document.querySelector('[role="dialog"][data-variant="screen"]');
  assert.ok(dialog);
  const text = dialog.textContent ?? "";
  assert.match(text, /Left eyebrow cut.*No contact.*Keep contact off/);
  assert.match(text, /Left elbow graze.*Daily care.*Keep the left elbow graze clean and covered/);
  assert.match(text, /Precautions.*Do not burst blisters/);
  await act(async () => root.unmount());
  container.remove();
});
