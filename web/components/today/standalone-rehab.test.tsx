import test from "node:test";
import assert from "node:assert/strict";
import { act } from "react";
import { createRoot } from "react-dom/client";
import { window as domWindow } from "../test-dom";

import { StandaloneRehab } from "./standalone-rehab";
import { COMPLETION_CELEBRATION_EVENT } from "@/lib/xp-events";
import type { TodayCommandView } from "@/lib/types";

function rehabDay(completion: string): TodayCommandView {
  return {
    active_plan: { id: null, name: null, phase: null },
    today: {
      training_day: "2026-08-01", recommendation_state: "train", decision_tier: "train", warnings: [],
      next_session: { session_id: "rehab-2026-08-01", title: "Today's rehab", session_relation: "today" },
      session_scope: "today", session_label: "Today's rehab", completion_status: completion,
    },
    live_prescription: {
      revision: "a".repeat(64), safety_hold: false, frozen: false, rehab_only: true, changes: [],
      session: { session_id: "rehab-2026-08-01", title: "Today's rehab", session_type: "rehab", completion_status: completion,
        blocks: [{ block_id: "rehab-1", block_type: "rehab", display_name: "Calf raises" }] },
    },
    risk_watch: [], open_injuries: [], week_summary: {}, quick_actions: [],
  } as unknown as TodayCommandView;
}

async function tap(completion: string, label: string, saved: string,
  awards: Array<{ id: string; amount: number }> = [{ id: "award-1", amount: 25 }]): Promise<unknown[]> {
  const container = document.createElement("div"); document.body.appendChild(container);
  const root = createRoot(container);
  const celebrations: unknown[] = [];
  const onCelebrate = (event: Event) => celebrations.push((event as CustomEvent).detail);
  domWindow.addEventListener(COMPLETION_CELEBRATION_EVENT, onCelebrate);
  const original = globalThis.fetch;
  globalThis.fetch = (async () => new Response(JSON.stringify({
    completion: { id: "completion-1" }, completion_status: saved, rehab_response_prompts: [],
    session_xp_awards: awards,
  }), { status: 200 })) as typeof fetch;
  try {
    await act(async () => { root.render(<StandaloneRehab state={rehabDay(completion)} token="token" unavailable={false} onRefresh={async () => {}} />); });
    const button = Array.from(container.querySelectorAll("button")).find((b) => b.textContent?.trim() === label);
    assert.ok(button, `${label} button`);
    await act(async () => { button.dispatchEvent(new domWindow.MouseEvent("click", { bubbles: true })); });
    return celebrations;
  } finally {
    domWindow.removeEventListener(COMPLETION_CELEBRATION_EVENT, onCelebrate);
    globalThis.fetch = original; act(() => root.unmount()); container.remove();
  }
}

test("completing standalone rehab as shown celebrates RECOVERY COMPLETE with the XP it earned", async () => {
  assert.deepEqual(await tap("not_started", "Complete rehab as shown", "done"), [{ xp: 25, activity: "rehab" }]);
});

test("modified or stopped standalone rehab is not a full routine and never celebrates", async () => {
  assert.deepEqual(await tap("not_started", "Modified rehab", "modified"), []);
  assert.deepEqual(await tap("started", "Stopped rehab", "modified"), []);
});

test("a rehab day already logged as done does not celebrate again", async () => {
  assert.deepEqual(await tap("done", "Complete rehab as shown", "done"), []);
});

test("standalone rehab counts each XP award once, by award id", async () => {
  const awards = [{ id: "award-1", amount: 25 }, { id: "award-1", amount: 25 }, { id: "award-2", amount: 50 }];
  assert.deepEqual(await tap("not_started", "Complete rehab as shown", "done", awards), [{ xp: 75, activity: "rehab" }]);
});
