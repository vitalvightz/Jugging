import test from "node:test";
import assert from "node:assert/strict";
import "./test-dom";
import { act } from "react";
import { createRoot } from "react-dom/client";
import { AppSessionContext } from "./auth-provider";
import { HomeFightIQ } from "./home-fight-iq";
import { ToastProvider } from "./toast-provider";
import { TodayScreen } from "./today-screen";
import type { TodayCommandView } from "@/lib/types";

test("a failed post-save refresh keeps the check-in form mounted and offers retry", async () => {
  const originalFetch = globalThis.fetch;
  let todayReads = 0;
  const state: TodayCommandView = { active_plan: {id: "plan-1", name: "Camp", phase: "SPP"},
    today: {training_day: "2026-10-07", recommendation_state: "not_checked_in",
      decision_tier: "not_checked_in", warnings: [], next_session: {}, completion_status: "not_started",
      session_scope: "none", session_label: "No session"},
    open_injuries: [], risk_watch: [], week_summary: {}, quick_actions: [] };
  const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), {status});
  globalThis.fetch = (async (input: string) => {
    if (String(input).endsWith("/api/today")) {
      return ++todayReads === 1 ? json(state) : json({detail: "Temporarily unavailable"}, 400);
    }
    if (String(input).endsWith("/api/today/checkin")) {
      return json({recommendation_state: "train_as_planned"});
    }
    if (String(input).includes("/api/plans/")) return json({outputs: {}});
    return json({logs: [], pending: [], rehab_response_prompts: []});
  }) as typeof fetch;
  const container = document.createElement("div");
  document.body.appendChild(container);
  const root = createRoot(container);
  try {
    await act(async () => { root.render(<AppSessionContext.Provider value={{isReady: true,
      isMeHydrated: true, hasTransientMeError: false, session: {access_token: "test-token"}, me: null,
      previewAppearanceMode: () => {}, refreshMe: async () => {}, replaceMe: () => {}, signOut: async () => {}}}>
      <ToastProvider><TodayScreen /></ToastProvider>
    </AppSessionContext.Provider>); });
    const form = container.querySelector("form")!;
    assert.ok(form);
    const submit = form.querySelector<HTMLButtonElement>('[type="submit"]')!;
    await act(async () => { submit.click(); });
    assert.equal(todayReads, 2);
    assert.equal(container.querySelector("form"), form);
    assert.match(container.textContent ?? "", /Today couldn’t refresh/);
    assert.match(container.textContent ?? "", /Try again/);
    assert.equal(submit.disabled, false);
  } finally {
    await act(async () => { root.unmount(); });
    container.remove();
    globalThis.fetch = originalFetch;
  }
});

test("a refresh keeps the guidance in place, dimmed, instead of collapsing it to a line", async () => {
  const originalFetch = globalThis.fetch;
  let todayReads = 0;
  let releaseRefresh!: () => void;
  const refreshHeld = new Promise<void>(resolve => { releaseRefresh = resolve; });
  const state: TodayCommandView = { active_plan: {id: "plan-1", name: "Camp", phase: "SPP"},
    today: {training_day: "2026-10-07", recommendation_state: "not_checked_in",
      decision_tier: "not_checked_in", warnings: [], next_session: {}, completion_status: "not_started",
      session_scope: "none", session_label: "No session"},
    open_injuries: [], risk_watch: [], week_summary: {}, quick_actions: [] };
  const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), {status});
  globalThis.fetch = (async (input: string) => {
    if (String(input).endsWith("/api/today")) {
      if (++todayReads > 1) await refreshHeld;
      return json(state);
    }
    if (String(input).endsWith("/api/today/checkin")) return json({recommendation_state: "train_as_planned"});
    if (String(input).includes("/api/plans/")) return json({outputs: {}});
    return json({logs: [], pending: [], rehab_response_prompts: []});
  }) as typeof fetch;
  const container = document.createElement("div");
  document.body.appendChild(container);
  const root = createRoot(container);
  try {
    await act(async () => { root.render(<AppSessionContext.Provider value={{isReady: true,
      isMeHydrated: true, hasTransientMeError: false, session: {access_token: "test-token"}, me: null,
      previewAppearanceMode: () => {}, refreshMe: async () => {}, replaceMe: () => {}, signOut: async () => {}}}>
      <ToastProvider><TodayScreen /></ToastProvider>
    </AppSessionContext.Provider>); });
    // Before the check-in the verdict is the guidance that leads Today.
    const banner = container.querySelector("[data-verdict]");
    assert.ok(banner);
    const submit = container.querySelector<HTMLButtonElement>('form [type="submit"]')!;
    await act(async () => { submit.click(); });
    assert.equal(todayReads, 2);

    // Mid-refresh: the same guidance element, marked stale, with the status beside it.
    assert.equal(container.querySelector("[data-verdict]"), banner);
    assert.ok(banner.closest('[aria-busy="true"]'));
    const status = [...container.querySelectorAll('[role="status"]')].find(node => node.textContent === "Updating Today…");
    assert.ok(status);

    await act(async () => { releaseRefresh(); await new Promise(resolve => setTimeout(resolve, 0)); });
    assert.equal(container.querySelector('[aria-busy="true"]'), null);
    assert.ok(![...container.querySelectorAll('[role="status"]')].some(node => node.textContent === "Updating Today…"));
  } finally {
    releaseRefresh();
    await act(async () => { root.unmount(); });
    container.remove();
    globalThis.fetch = originalFetch;
  }
});

async function renderToday(state: TodayCommandView, me: unknown) {
  const originalFetch = globalThis.fetch;
  const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), {status});
  globalThis.fetch = (async (input: string) => {
    if (String(input).endsWith("/api/today")) return json(state);
    if (String(input).includes("/api/training/history")) return json({sessions: []});
    return json({logs: [], pending: [], rehab_response_prompts: []});
  }) as typeof fetch;
  const container = document.createElement("div");
  document.body.appendChild(container);
  const root = createRoot(container);
  await act(async () => { root.render(<AppSessionContext.Provider value={{isReady: true,
    isMeHydrated: true, hasTransientMeError: false, session: {access_token: "test-token"},
    me: me as never, previewAppearanceMode: () => {}, refreshMe: async () => {}, replaceMe: () => {},
    signOut: async () => {}}}>
    <ToastProvider><TodayScreen /></ToastProvider>
  </AppSessionContext.Provider>); });
  return {container, cleanup: async () => {
    await act(async () => { root.unmount(); });
    container.remove();
    globalThis.fetch = originalFetch;
  }};
}

const NO_PLAN_STATE: TodayCommandView = { active_plan: {},
  today: {training_day: "2026-10-07", recommendation_state: "not_checked_in", decision_tier: "not_checked_in",
    warnings: [], next_session: {}, completion_status: "not_started", session_scope: "none", session_label: "No session"},
  open_injuries: [], risk_watch: [], week_summary: {}, quick_actions: [] };
const CONSENTED = {profile: {role: "athlete", health_consent_granted: true, athlete_timezone: "Europe/London"}, plan_count: 0};

test("Watch studied state belongs to the athlete, not the browser", async () => {
  const day = NO_PLAN_STATE.today.training_day;
  const key = "unlxck:watch-studied:v1";
  const state: TodayCommandView = {...NO_PLAN_STATE, today: {...NO_PLAN_STATE.today,
    daily_watch_unlocked: true, daily_watch: {title: "Footwork", insight: "Control distance",
      objective: null, instructions: [], is_recovery_day: false, fight_iq: null, education: null, video: null}}};
  window.localStorage.setItem(key, day);
  window.localStorage.setItem(`${key}:athlete-a`, day);
  try {
    for (const [athleteId, studied] of [["athlete-a", true], ["athlete-b", false]] as const) {
      const {container, cleanup} = await renderToday(state,
        {...CONSENTED, profile: {...CONSENTED.profile, athlete_id: athleteId}});
      try {
        assert.doesNotMatch(container.textContent ?? "", /Control distance/);
        assert.equal(container.querySelector('section[aria-labelledby="daily-watch-heading"]')?.hasAttribute("data-studied"), studied);
        assert.equal(container.querySelector('section[aria-labelledby="daily-watch-heading"]')?.textContent?.includes("Viewed today"), studied);
      } finally { await cleanup(); }
    }
  } finally {
    window.localStorage.removeItem(key);
    window.localStorage.removeItem(`${key}:athlete-a`);
  }
});

test("the rest-day Watch keeps its insight inside the opened Watch", async () => {
  const watch = {title: "Footwork", insight: "Control distance",
    objective: null, instructions: [], is_recovery_day: true, fight_iq: null, education: null, video: null};
  for (const unlocked of [false, true]) {
    const {container, cleanup} = await renderToday({...NO_PLAN_STATE, today: {...NO_PLAN_STATE.today,
      daily_watch: watch, daily_watch_unlocked: unlocked}}, CONSENTED);
    try {
      const card = container.querySelector('section[aria-labelledby="daily-watch-heading"]');
      assert.ok(card);
      assert.doesNotMatch(card.textContent ?? "", /Control distance/);
      const open = card.querySelector<HTMLButtonElement>('button[aria-label="Open today\'s Watch"]');
      if (unlocked) {
        assert.ok(open);
        await act(async () => { open.click(); });
        assert.match(document.querySelector('[role="dialog"]')?.textContent ?? "", /Control distance/);
      } else {
        assert.equal(open, null);
        assert.ok(card.querySelector('a[href="#today-checkin"]'));
      }
    } finally { await cleanup(); }
  }
});

test("Watch activities use the check-in gate and share completion between Today and Home", async () => {
  const athleteId = "education-athlete";
  const day = NO_PLAN_STATE.today.training_day;
  const me = {...CONSENTED, profile: {...CONSENTED.profile, athlete_id: athleteId}};
  const explanation = "Distance changes which moves you can use.";
  const openSelector = 'button[aria-label="Open today\'s Watch"]';
  const dialog = () => document.querySelector('[role="dialog"]');

  for (const kind of ["myth_or_fact", "did_you_know", "tactical_watch"] as const) {
    const answer = kind === "myth_or_fact" ? "Fact" as const : null;
    const film = kind === "tactical_watch";
    const watch = {title: film ? "Film briefing" : answer ? "Myth or Fact" : "Did You Know", insight: "Range matters.",
      objective: film ? explanation : null, instructions: [], is_recovery_day: true, fight_iq: null, video: null,
      education: film ? null : {key: answer ? "MF-1" : "DYK-1", explanation, answer}};
    const state = (unlocked: boolean): TodayCommandView => ({...NO_PLAN_STATE, today: {
      ...NO_PLAN_STATE.today, daily_watch: watch, daily_watch_unlocked: unlocked,
    }});
    const locked = await renderToday(state(false), me);
    try {
      assert.equal(locked.container.querySelector(openSelector), null);
      assert.ok(locked.container.querySelector('a[href="#today-checkin"]'));
    } finally { await locked.cleanup(); }

    try {
      const unlocked = await renderToday(state(true), me);
      try {
        await act(async () => { unlocked.container.querySelector<HTMLButtonElement>(openSelector)!.click(); });
        assert.ok(dialog()?.textContent?.includes(watch.insight));
        if (answer) {
          assert.ok(!dialog()?.textContent?.includes(explanation));
          assert.doesNotMatch(unlocked.container.textContent ?? "", /View result/);
          const options = dialog()!.querySelectorAll<HTMLButtonElement>('[role="group"] button');
          assert.deepEqual([...options].map(option => option.textContent), ["Myth", "Fact"]);
          await act(async () => { options[0].click(); });
          assert.equal(options[0].getAttribute("data-result"), "incorrect");
          assert.equal(options[1].getAttribute("data-result"), "correct");
          await act(async () => { options[1].click(); });
          assert.match(dialog()!.textContent ?? "", /Not quite/);
        } else {
          assert.equal(dialog()!.querySelector('[role="group"]'), null);
        }
        assert.ok(dialog()?.textContent?.includes(explanation));
      } finally { await unlocked.cleanup(); }

      const reopened = await renderToday(state(true), me);
      try {
        assert.match(reopened.container.textContent ?? "", answer ? /View result/ : /Viewed today/);
        await act(async () => { reopened.container.querySelector<HTMLButtonElement>(openSelector)!.click(); });
        assert.ok(dialog()?.textContent?.includes(explanation));
      } finally { await reopened.cleanup(); }

      const homeContainer = document.createElement("div");
      document.body.appendChild(homeContainer);
      const homeRoot = createRoot(homeContainer);
      const activities = {myth_or_fact: null, did_you_know: null, tactical_watch: null,
        [kind]: watch};
      const today = {...state(true).today, watch_activities: activities};
      try {
        await act(async () => { homeRoot.render(<HomeFightIQ today={today} athleteId={athleteId} />); });
        assert.match(homeContainer.querySelector("button")?.textContent ?? "", /Completed/);
      } finally {
        await act(async () => { homeRoot.unmount(); });
        homeContainer.remove();
      }
    } finally {
      if (watch.education) {
        window.localStorage.removeItem(`unlxck:watch-answer:v1:${athleteId}:${day}:${watch.education.key}`);
      }
      window.localStorage.removeItem(`unlxck:watch-studied:v1:${athleteId}${watch.education ? `:${watch.education.key}` : ""}`);
    }
  }
});

test("without a plan, the same Today shares logging, injuries and the daily check-in", async () => {
  const {container, cleanup} = await renderToday(NO_PLAN_STATE, CONSENTED);
  try {
    assert.equal(container.querySelectorAll("h1").length, 1);
    // The check-in leads: its questions sit inside the verdict card, and the
    // status tiles that would only repeat "check-in due" are not shown.
    assert.match(container.querySelector("[data-verdict]")?.textContent ?? "", /Check-in due$/);
    assert.equal(container.querySelector('[aria-label="Today command status"]'), null);
    assert.ok(container.querySelector("section[data-tone] #today-checkin.today-checkin-embedded form"));
    assert.equal(container.querySelector("#today-session"), null);
    assert.equal(container.querySelector("#today-decision"), null);
    assert.ok(container.querySelector("#today-training-log [aria-label='Log session']"));
    assert.ok(container.querySelector(".today-injury-add-trigger"));
    assert.match(container.textContent ?? "", /Generate my S&C plan/);
    assert.equal(container.querySelector('[aria-label="Quick actions"] a[href="/plans/custom"]')?.textContent?.trim(), "Add my plan");
    assert.doesNotMatch(container.textContent ?? "", /View plan/);
  } finally { await cleanup(); }
});

test("without a plan, a current injury hold still leads Today", async () => {
  const held: TodayCommandView = {...NO_PLAN_STATE,
    today: {...NO_PLAN_STATE.today, recommendation_state: "pull_back", decision_tier: "stop"},
    open_injuries: [{id: "flag-1", athlete_id: "athlete-1", source: "checkin", body_area: "left knee",
      description: "sharp pain", severity: "severe", status: "open", created_at: "2026-10-07T08:00:00Z",
      updated_at: "2026-10-07T08:00:00Z"}]};
  const {container, cleanup} = await renderToday(held, CONSENTED);
  try {
    // The verdict header leads in red with a plain headline; the panel carries the reason.
    assert.equal(container.querySelector("section[data-tone]")?.getAttribute("data-tone"), "red");
    assert.match(container.querySelector("[data-verdict]")?.textContent ?? "", /^(No training today|Injury hold)$/);
    assert.match(container.querySelector("#today-decision")?.textContent ?? "", /Active severe injury: Left knee/);
    // Decided, so the verdict is a slim status line; the injury card carries the count.
    assert.ok(container.querySelector("details > summary [data-verdict]"));
    assert.equal(container.querySelector('[aria-label="Today command status"]'), null);
    assert.equal(container.querySelector("#today-checkin"), null);
  } finally { await cleanup(); }
});

test("a full stop omits a redundant activity list and keeps medical advice", async () => {
  const held: TodayCommandView = {...NO_PLAN_STATE, today: {...NO_PLAN_STATE.today,
    recommendation_state: "pull_back", decision_tier: "stop",
    recommendation_reason: "No training today.\nRed flag detected.\nNo sparring, live rounds, clinch work, hard bag work, or conditioning.\nSeek medical advice.",
  }};
  const {container, cleanup} = await renderToday(held, CONSENTED);
  try {
    const summary = container.querySelector("details > summary:has([data-verdict])");
    assert.match(summary?.textContent ?? "", /No training today.*Seek medical advice/);
    assert.doesNotMatch(container.textContent ?? "", /No sparring, live rounds/);
  } finally { await cleanup(); }
});

test("without health-data consent the injury form is not offered", async () => {
  const {container, cleanup} = await renderToday(NO_PLAN_STATE,
    {...CONSENTED, profile: {...CONSENTED.profile, health_consent_granted: false}});
  try {
    assert.equal(container.querySelector(".today-injury-add-trigger"), null);
    assert.match(container.querySelector("#today-injury")?.textContent ?? "", /needs health-data consent/);
  } finally { await cleanup(); }
});

test("withdrawn consent never hides an injury that is already restricting training", async () => {
  const withInjury: TodayCommandView = {...NO_PLAN_STATE, open_injuries: [{id: "flag-1", athlete_id: "athlete-1",
    source: "checkin", body_area: "left knee", description: "sprain", severity: "moderate", status: "open",
    created_at: "2026-10-07T08:00:00Z", updated_at: "2026-10-07T08:00:00Z"}]};
  const {container, cleanup} = await renderToday(withInjury,
    {...CONSENTED, profile: {...CONSENTED.profile, health_consent_granted: false}});
  try {
    assert.ok(container.querySelector(".today-injury-item"));
    assert.doesNotMatch(container.textContent ?? "", /needs health-data consent/);
  } finally { await cleanup(); }
});

test("a plan-free check-in sends no plan and no invented phase", async () => {
  const {container, cleanup} = await renderToday(NO_PLAN_STATE, CONSENTED);
  const bodies: Array<Record<string, unknown>> = [];
  const previousFetch = globalThis.fetch;
  globalThis.fetch = (async (input: string, init?: RequestInit) => {
    if (String(input).endsWith("/api/today/checkin")) {
      bodies.push(JSON.parse(String(init?.body ?? "{}")));
      return new Response(JSON.stringify({recommendation_state: "train_as_planned", recommendation_reason: "",
        triggers: [], training_day: "2026-10-07"}), {status: 201});
    }
    return previousFetch(input, init);
  }) as typeof fetch;
  try {
    const submit = container.querySelector<HTMLButtonElement>('#today-checkin [type="submit"]')!;
    await act(async () => { submit.click(); });
    assert.equal(bodies.length, 1);
    assert.equal("plan_id" in bodies[0], false);
    assert.equal("phase" in bodies[0], false);
    assert.equal(bodies[0].sleep, "good");
  } finally {
    globalThis.fetch = previousFetch;
    await cleanup();
  }
});

test("a clean plan-free result never describes a session that does not exist", async () => {
  const checkedIn: TodayCommandView = {...NO_PLAN_STATE, today: {...NO_PLAN_STATE.today,
    recommendation_state: "train_as_planned", decision_tier: "green",
    recommendation_reason: "No warning signs today.\nYour sleep, body, and pain checks are all clear today.\n"
      + "Train as your coach plans and stop anything that hurts."}};
  const {container, cleanup} = await renderToday(checkedIn, CONSENTED);
  try {
    const lead = container.querySelector("section.today-shell")?.textContent ?? "";
    // The status line leads with the action; nothing in it describes a session.
    assert.match(lead, /Train as your coach plans/);
    assert.doesNotMatch(lead, /medical clearance/);
    assert.doesNotMatch(lead, /Session unchanged|planned session|planned work/);
    // Green is a static status line (no dropdown) that keeps its instruction.
    assert.equal(container.querySelector('[aria-label="Today command status"]'), null);
    const verdict = container.querySelector("[data-verdict]");
    assert.equal(verdict?.textContent, "Green light");
    assert.equal(verdict?.closest("details"), null);
    assert.match(verdict?.parentElement?.textContent ?? "", /Train as your coach plans/);
    assert.equal(container.querySelector("#today-checkin"), null);
  } finally { await cleanup(); }
});

test("without consent a plan-free athlete is not asked for readiness data", async () => {
  const {container, cleanup} = await renderToday(NO_PLAN_STATE,
    {...CONSENTED, profile: {...CONSENTED.profile, health_consent_granted: false}});
  try {
    assert.equal(container.querySelector("#today-checkin"), null);
    // No check-in to ask for and nothing decided: a plain "Today" header.
    assert.equal(container.querySelector("[data-verdict]")?.textContent, "Today");
  } finally { await cleanup(); }
});

test("arriving from a new plan re-reads Today until that plan is active, then drops the param", async () => {
  const originalFetch = globalThis.fetch;
  const original = `${window.location.pathname}${window.location.search}`;
  window.history.replaceState(null, "", "/today?plan=plan-new");
  let todayReads = 0;
  const lagging: TodayCommandView = {...NO_PLAN_STATE};
  const ready: TodayCommandView = {...NO_PLAN_STATE, active_plan: {id: "plan-new", name: "Camp", phase: "GPP"}};
  const json = (body: unknown) => new Response(JSON.stringify(body), {status: 200});
  globalThis.fetch = (async (input: string) => {
    if (String(input).endsWith("/api/today")) return json(++todayReads === 1 ? lagging : ready);
    if (String(input).includes("/api/plans/")) return json({outputs: {}});
    if (String(input).includes("/api/training/history")) return json({sessions: []});
    return json({logs: [], pending: [], rehab_response_prompts: []});
  }) as typeof fetch;
  const container = document.createElement("div");
  document.body.appendChild(container);
  const root = createRoot(container);
  try {
    await act(async () => { root.render(<AppSessionContext.Provider value={{isReady: true,
      isMeHydrated: true, hasTransientMeError: false, session: {access_token: "test-token"},
      me: CONSENTED as never, previewAppearanceMode: () => {}, refreshMe: async () => {}, replaceMe: () => {},
      signOut: async () => {}}}>
      <ToastProvider><TodayScreen /></ToastProvider>
    </AppSessionContext.Provider>); });
    // The lagging read never surfaces as a plan-free Today.
    assert.equal(todayReads, 1);
    assert.ok(container.querySelector('[aria-label="Loading Today"]'));
    assert.doesNotMatch(container.textContent ?? "", /Generate my S&C plan/);

    await act(async () => { await new Promise(resolve => setTimeout(resolve, 1700)); });
    assert.equal(todayReads, 2);
    assert.equal(container.querySelector('[aria-label="Loading Today"]'), null);
    assert.match(container.textContent ?? "", /View plan/);
    assert.equal(new URLSearchParams(window.location.search).get("plan"), null);
  } finally {
    await act(async () => { root.unmount(); });
    container.remove();
    globalThis.fetch = originalFetch;
    window.history.replaceState(null, "", original);
  }
});

for (const lateCompletion of [false, true]) test(`new active programme summary waits for metadata, consumes once, and preserves a rest day (late completion: ${lateCompletion})`, async () => {
  const { offerProgrammeArrival, hasProgrammeArrival } = await import("@/lib/programme-arrival");
  const originalFetch = globalThis.fetch;
  window.localStorage.removeItem("unlxck:programme-arrival-seen:plan-new");
  window.history.replaceState(null, "", "/today");
  window.localStorage.removeItem("discovery-full-plan-seen");
  if (!lateCompletion) offerProgrammeArrival("plan-new");
  let release!: (value: Response) => void;
  const detail = new Promise<Response>(resolve => { release = resolve; });
  const state = {...NO_PLAN_STATE, active_plan: {id: "plan-new", name: "Camp", phase: "GPP", fight_date: "2026-12-01"}};
  const json = (body: unknown) => new Response(JSON.stringify(body), {status: 200});
  globalThis.fetch = (async (input: string) => {
    if (String(input).endsWith("/api/today")) return json(state);
    if (String(input).includes("/api/plans/")) return detail;
    if (String(input).includes("/api/training/history")) return json({sessions: []});
    return json({logs: [], pending: [], rehab_response_prompts: []});
  }) as typeof fetch;
  const container = document.createElement("div");
  document.body.appendChild(container);
  let root = createRoot(container);
  const render = () => <AppSessionContext.Provider value={{isReady: true, isMeHydrated: true,
    hasTransientMeError: false, session: {access_token: `arrival-token-${lateCompletion}`}, me: CONSENTED as never,
    previewAppearanceMode: () => {}, refreshMe: async () => {}, replaceMe: () => {}, signOut: async () => {}}}>
    <ToastProvider><TodayScreen /></ToastProvider></AppSessionContext.Provider>;
  try {
    await act(async () => { root.render(render()); });
    if (lateCompletion) await act(async () => offerProgrammeArrival("plan-new"));
    assert.equal(hasProgrammeArrival("plan-new"), true);
    assert.doesNotMatch(container.textContent ?? "", /Your camp is ready/);
    await act(async () => { release(json({outputs: {structured_plan: {
      athlete_context: {sport_profile: "Boxing, 3 x 3 rounds; primary focus speed, with footwork as the main limiter..", experience_level: "Intermediate"},
      weeks: [{week_index: 1, days: []}, {week_index: 2, days: []}],
    }}})); });
    assert.match(container.textContent ?? "", /Your camp is ready/);
    assert.match(container.textContent ?? "", /2-week boxing camp/);
    assert.equal(hasProgrammeArrival("plan-new"), false);
    assert.doesNotMatch(container.textContent ?? "", /primary focus|limiter|Tap “View Full Plan”/);
    assert.equal(container.querySelector('[aria-label="Dismiss full plan tip"]'), null);
    assert.equal(container.querySelectorAll('a[href="/plans/plan-new"]').length, 1);
    assert.doesNotMatch(container.textContent ?? "", /Go to Session/);
    assert.match(container.textContent ?? "", /No plan session today/);
    await act(async () => { root.unmount(); });
    root = createRoot(container);
    await act(async () => { root.render(render()); });
    assert.doesNotMatch(container.textContent ?? "", /Your camp is ready/);
  } finally {
    await act(async () => { root.unmount(); });
    container.remove(); globalThis.fetch = originalFetch;
    window.history.replaceState(null, "", "/today"); window.sessionStorage.clear();
    window.localStorage.removeItem("discovery-full-plan-seen");
  }
});
