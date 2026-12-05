# API performance baseline in Sentry

This follows [PR #2155](https://github.com/vitalvightz/Jugging/pull/2155). The beta scope combines the [Home and Today startup audit](app-open-critical-path-2026-11-05.md) with the generation submission and status paths hardened in #2155.

| Journey | Browser entry | API transaction routes |
| --- | --- | --- |
| Home startup | `/` | `/api/me`, `/api/today` |
| Today readiness | `/today` | `/api/today` |
| Plan generation and polling | `/generate` and the submission/status requests | `/api/plans/generate`, `/api/generation-jobs/active`, `/api/generation-jobs/latest`, `/api/generation-jobs/{job_id}` |

## Enable for beta

- Deploy the nullable generation trace and sampling-context columns and the insert trigger through the existing Supabase migration flow. Both the normal insert and the daily-cap RPC carry the SDK's HTTP trace header. The worker shares the API's existing `SENTRY_DSN`. The worker inherits the sampled decision and the allowlisted Sentry sampling fields. The trigger drops transaction names, arbitrary baggage and application data. The deployment schema check requires both columns and the capture function.
- Set `NEXT_PUBLIC_UNLXCK_SENTRY_BETA_TRACING=1` for the beta frontend build and `UNLXCK_SENTRY_BETA_TRACING=1` on its API. Use the switches only in the beta deployment. The signed-out landing page and Home share `/`, so the beta frontend samples both at this route. Distributed requests and generation attempts follow the upstream decision. Remove both settings and rebuild the frontend to revert to ordinary sampling. Unrelated traffic retains its configured rate. Sentry ingestion quotas and retention still apply.
- Leave browser traffic on the existing Next.js rewrite. Direct requests from CORS-approved origins also support trace headers and Resource Timing. The rewrite's browser timing includes the Next.js-to-API hop in time to first byte. Browser DNS and connection timings refer to the origin the browser actually contacted.

## Collect baseline measurements

1. Use a beta account to open Home in a fresh browser tab, open or refresh Today, and submit a plan and wait for status polling. Use the same environment, release and capture window for comparisons. Record each response's `X-Request-ID` from the Network panel.
2. In Sentry Explore, use the backend project and filter to `span.op:http.server` for API totals. Use the route templates in the table as the `transaction` filter, matching the transaction name shown on the trace. Group by `transaction` and display `count()`, `p50(span.duration)`, `p75(span.duration)` and `p95(span.duration)`. Use a separate frontend query for pageload/navigation and `ui.api` transactions when comparing browser and API timings.
3. For phase timing, use the same release and time range, filter `span.op` to the `auth.*`, `profile.*`, `supabase.*` and `generation.*` operations below and group by `transaction` and `span.op` with the same four columns. Query `generation.job` separately in the backend project. Read `app` and `db` from `Server-Timing`, or inspect the `app_ms` attribute on the API transaction. Report counts alongside percentiles and distinguish failed responses and retries when comparing releases. Several child spans can occur on one request, so span counts and request counts can differ.
4. Open an API transaction using its `request_id` tag and inspect the trace waterfall. Match the browser fetch span ID to the API transaction's parent span ID. Match the enqueue trace to the worker transaction, which continues from the Data API insert/RPC span. For an approved direct origin, check `PerformanceResourceTiming.requestStart`, `responseStart`, `responseEnd` and `serverTiming` for that URL. For Sentry, inspect the browser HTTP span's `http.request.*` timing attributes.

| Signal | Boundary |
| --- | --- |
| API transaction | Existing ASGI request transaction |
| `app` | Middleware entry through response creation, including dependencies, endpoint logic and response serialization |
| `auth.resolve_user`, `profile.ensure` | Token resolution and profile ensure/mapping respectively. Browser `Server-Timing` also carries the existing safe auth mode and profile duration |
| `db` and `supabase.*` | `db` sums Data API HTTP attempts. Sentry's existing HTTPX spans distinguish queries, RPCs, auth calls and compact generation status RPCs. `supabase.today_readiness` measures the logical readiness check-in read and may contain a cache hit |
| `generation.queue_wait` | Stored job creation to first successful claim when both timestamps are present |
| `generation.stage1`, `generation.stage2`, `generation.persist` | Planner invocation through result delivery, Stage 2 finalizer, and the final or triage persistence operation |

Durations overlap. For example, an auth or profile span can contain a Supabase HTTP span, and parallel Data API attempts can sum to more than `app`. Data API spans include transport and PostgREST latency. They cannot isolate SQL execution or the database statements inside an RPC. Sentry's fetch instrumentation supplies browser Resource Timing when a resource entry arrives in time. Later standalone requests can finish their parent at headers, so check the browser entry for body transfer when Sentry lacks it.

FastAPI's Pydantic response fast path combines validation and serialization internally. There is no isolated `response.serialize` span in this change. The app timing includes that work. Stage 1 measures the subprocess from the parent, including process startup and result delivery. Generation status polls are independent HTTP traces. Existing jobs created before the migration may lack enqueue context, and reclaimed attempts have no fresh enqueue timestamp. Older jobs without stored trace context still run. Worker error telemetry retains exception types and code locations with message text, source snippets, locals and request data removed.

Local fixtures verify instrumentation and trace linkage. No production percentile or sample count has been collected here.
