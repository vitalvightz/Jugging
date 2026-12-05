import * as Sentry from "@sentry/nextjs";
import { isAuditedApi, safeEndpoint } from "./lib/api-measurements";

// Session Replay is deliberately absent and must not be
// reintroduced without the compliance work that goes with it.
//
// Replay recorded 10% of all sessions and 100% of error sessions on a service
// whose users are athletes from age 13 up, entering injuries, pain, readiness
// and bodyweight. Two problems came with it, and neither was solved by the
// masking options it was configured with:
//
//   * it writes a session identifier to browser storage, which needs consent
//     under PECR reg. 6 — session recording is not "strictly necessary" for a
//     service the user requested, and UNLXCK has no consent mechanism; and
//   * it disclosed children's session data to a processor that the Privacy
//     Notice did not name and the processor register recorded as unused.
//
// Removing it takes UNLXCK out of PECR reg. 6 for this path entirely: error
// events themselves need no storage consent. See docs/cookies-and-local-storage.md.
//
// Adding replay back means, first: a consent mechanism defaulting to off, a
// DPIA covering recording of child sessions, and the Age Appropriate Design
// Code position on asking a 13-year-old for that consent.
const configuredApi = process.env.NEXT_PUBLIC_API_BASE_URL?.trim().replace(/\/$/, "");
const tracePropagationTargets = [
  /^\/api(?:\/|$)/,
  /^https:\/\/api\.unlxck\.com\/(?:api(?:[/?]|$)|health(?:[/?]|$))/,
];
if (configuredApi && /^https?:\/\//.test(configuredApi)) {
  const escaped = configuredApi.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  tracePropagationTargets.push(new RegExp(`^${escaped}/(?:api(?:[/?]|$)|health(?:[/?]|$))`));
}

Sentry.init({
  dsn: process.env.NEXT_PUBLIC_SENTRY_DSN,
  tracePropagationTargets,
  tracesSampler({ name, inheritOrSampleWith }) {
    const betaJourney = process.env.NEXT_PUBLIC_UNLXCK_SENTRY_BETA_TRACING === "1"
      && (name === "/" || name === "/today" || name === "/generate" || isAuditedApi(name));
    return inheritOrSampleWith(betaJourney || process.env.NODE_ENV === "development" ? 1 : 0.1);
  },
  beforeSendSpan(span) {
    if (span.op !== "http.client" && !span.op?.startsWith("resource.")) return span;
    const url = span.data?.["url.full"] ?? span.data?.url ?? span.description;
    let path = "";
    if (typeof url === "string") {
      try {
        path = new URL(url, location.href).pathname;
      } catch {
        // Keep a fixed description for malformed URLs.
      }
    }
    const data = Object.fromEntries(Object.entries(span.data ?? {}).filter(([key, value]) =>
      key === "http.method" || key === "http.request.method"
      || (typeof value === "number" && (key.startsWith("http.") || key.startsWith("network.")))));
    return { ...span, description: path.startsWith("/api/") ? safeEndpoint(path) : span.op, data };
  },
  beforeSendTransaction(event) {
    delete event.request;
    return event;
  },
  enableLogs: true,
  beforeSend(event) {
    // Count only; Sentry remains the sole exception store. No exception text,
    // URL, user metadata or medical content enters the behavioural table.
    const feature = Object.entries({ '/timer': 'timer', '/plans': 'plans', '/today': 'strength', '/nutrition': 'nutrition', '/history': 'history', '/onboarding': 'onboarding' }).find(([prefix]) => location.pathname.startsWith(prefix))?.[1];
    if (feature && event.exception) {
      void Promise.all([import('./lib/api'), import('./lib/supabase')]).then(async ([api, sb]) => {
        const session = (await sb.getSupabaseBrowserClient().auth.getSession()).data.session;
        if (session) await api.trackProductEvent(session.access_token, 'frontend_error', feature,
          event.event_id ? await api.productEventIdentity(event.event_id) : undefined);
      }).catch(() => {});
    }
    return event;
  },
});

document.addEventListener("click", (event) => {
  const target = event.target;
  if (!(target instanceof Element)) {
    return;
  }

  const actionButton = target.closest<HTMLButtonElement>(".plan-action-menu-popover button");
  const details = actionButton?.closest<HTMLDetailsElement>("details.plan-action-menu");
  if (details) {
    details.open = false;
  }
});

export const onRouterTransitionStart = Sentry.captureRouterTransitionStart;
