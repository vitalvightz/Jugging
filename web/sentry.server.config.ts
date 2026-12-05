import * as Sentry from "@sentry/nextjs";

Sentry.init({
  dsn: process.env.NEXT_PUBLIC_SENTRY_DSN,
  tracesSampler({ name, attributes, normalizedRequest, inheritOrSampleWith }) {
    const url = normalizedRequest?.url;
    const route = url && URL.canParse(url, "http://localhost")
      ? new URL(url, "http://localhost").pathname
      : attributes?.["url.path"] ?? attributes?.["http.target"] ?? name.replace(/^GET /, "");
    const betaJourney = process.env.NEXT_PUBLIC_UNLXCK_SENTRY_BETA_TRACING === "1"
      && typeof route === "string" && /^(?:\/|\/today|\/generate)$/.test(route.split("?")[0]);
    return inheritOrSampleWith(betaJourney || process.env.NODE_ENV === "development" ? 1 : 0.1);
  },
  enableLogs: true,
});
