from __future__ import annotations

import copy
import os
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlsplit

import sentry_sdk
from sentry_sdk.integrations.logging import LoggingIntegration
from sentry_sdk.integrations.openai import OpenAIIntegration

from .settings import env_flag

_SENSITIVE_KEYS = frozenset(
    {
        "access_token",
        "api_key",
        "athlete_email",
        "athlete_name",
        "athlete_profile",
        "authorization",
        "cookie",
        "email",
        "goal",
        "goals",
        "injuries",
        "injury",
        "intake",
        "name",
        "notes",
        "openai_api_key",
        "pain",
        "plan",
        "program",
        "programme",
        "prompt",
        "refresh_token",
        "service_role_key",
        "set-cookie",
        "supabase_anon_key",
        "supabase_service_role_key",
        "supabase_token",
        "token",
    }
)

_REDACTED = "[Filtered]"


def _parse_traces_sample_rate() -> float:
    raw_value = os.getenv("SENTRY_TRACES_SAMPLE_RATE", "0.1").strip()
    try:
        return float(raw_value)
    except ValueError:
        return 0.1


def _is_sensitive_key(key: object) -> bool:
    normalized = str(key).strip().lower().replace("-", "_")
    if normalized in _SENSITIVE_KEYS:
        return True
    return any(fragment in normalized for fragment in ("api_key", "authorization", "cookie", "secret", "token"))


def _scrub_sensitive_values(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {
            key: _REDACTED if _is_sensitive_key(key) else _scrub_sensitive_values(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_scrub_sensitive_values(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_scrub_sensitive_values(item) for item in value)
    return value


def scrub_sentry_event(event: dict[str, Any], hint: dict[str, Any] | None = None) -> dict[str, Any]:
    scrubbed = copy.deepcopy(event)
    request = scrubbed.get("request")
    if isinstance(request, dict):
        headers = request.get("headers")
        if isinstance(headers, dict):
            request["headers"] = _scrub_sensitive_values(headers)
        request.pop("data", None)
        request.pop("cookies", None)
        request.pop("env", None)

    return _scrub_sensitive_values(scrubbed)


def scrub_worker_error(event: dict[str, Any], _hint: dict[str, Any]) -> dict[str, Any] | None:
    """Keep exception types and code locations without exception text or inputs."""
    exceptions = event.get("exception", {}).get("values", [])
    if not exceptions:
        return None
    safe = {
        key: event[key] for key in ("event_id", "timestamp", "platform", "level", "environment", "release")
        if key in event
    }
    trace = event.get("contexts", {}).get("trace", {})
    safe["contexts"] = {"trace": {
        key: trace[key] for key in ("trace_id", "span_id", "parent_span_id") if key in trace
    }} if trace else {}
    safe["exception"] = {"values": [
        {
            "type": exception.get("type"),
            "stacktrace": {"frames": [
                {key: frame[key] for key in ("filename", "function", "lineno") if key in frame}
                for frame in (exception.get("stacktrace") or {}).get("frames", [])
            ]},
        }
        for exception in exceptions
    ]}
    return safe


_GENERATION_STATUS_RPCS = frozenset({
    "/rest/v1/rpc/get_generation_job_status_v2",
    "/rest/v1/rpc/get_latest_generation_job_status_v2",
    "/rest/v1/rpc/get_visible_active_generation_job_status_v2",
})


def scrub_sentry_transaction(event: dict[str, Any], _hint: dict[str, Any]) -> dict[str, Any]:
    event.pop("request", None)
    event = _scrub_sensitive_values(event)
    supabase_host = urlsplit(os.getenv("SUPABASE_URL", "")).netloc
    for span in event.get("spans", ()):
        if span.get("op") != "http.client":
            continue
        data = span.get("data", {})
        url = urlsplit(data.get("url") or "")
        operation = "http.client"
        if supabase_host and url.netloc == supabase_host:
            if url.path in _GENERATION_STATUS_RPCS:
                operation = "supabase.generation_status"
            elif url.path.startswith("/rest/v1/rpc/"):
                operation = "supabase.rpc"
            elif url.path.startswith("/rest/v1/"):
                operation = "supabase.query"
            elif url.path.startswith("/auth/v1/"):
                operation = "supabase.auth"
        span["op"] = operation
        span["description"] = operation
        span["data"] = {
            key: data[key] for key in ("http.method", "http.status_code") if key in data
        }
    return event


def init_sentry(*, enable_logs: bool = True) -> None:
    base_rate = _parse_traces_sample_rate()
    beta_sampling = env_flag("UNLXCK_SENTRY_BETA_TRACING")

    def traces_sampler(context: dict[str, Any]) -> float:
        parent = context.get("parent_sampled")
        if parent is not None:
            return float(parent)
        path = context.get("asgi_scope", {}).get("path", "")
        if beta_sampling and (
            path in {"/api/me", "/api/today", "/api/plans/generate"}
            or path.startswith("/api/generation-jobs/")
        ):
            return 1.0
        return base_rate

    sentry_sdk.init(
        dsn=os.getenv("SENTRY_DSN"),
        environment=os.getenv("SENTRY_ENVIRONMENT", "production"),
        traces_sampler=traces_sampler,
        send_default_pii=env_flag("SENTRY_SEND_DEFAULT_PII", False),
        enable_logs=enable_logs and env_flag("SENTRY_ENABLE_LOGS", True),
        integrations=[OpenAIIntegration(include_prompts=False)],
        # Keep worker exceptions available without forwarding existing log text
        # or attaching local variables from the generation pipeline.
        disabled_integrations=[] if enable_logs else [LoggingIntegration],
        include_local_variables=enable_logs,
        before_send=scrub_sentry_event if enable_logs else scrub_worker_error,
        before_send_transaction=scrub_sentry_transaction,
    )
