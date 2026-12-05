from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import httpx
import pytest
import sentry_sdk
from sentry_sdk.transport import Transport

from fastapi.testclient import TestClient

from api.app import create_app
from api import server_timing
from api.generation import orchestrator
from api.read_diagnostics import DiagnosticHttpClient
from api.sentry_config import init_sentry, scrub_sentry_event, scrub_worker_error
from support import FakeAuthService, FakeStage2Automator, FakeStore, _build_client, _build_request, seed_default_profiles


def test_scrub_sentry_event_removes_sensitive_request_data():
    event = {
        "request": {
            "headers": {
                "authorization": "Bearer secret-token",
                "cookie": "session=secret",
                "x-request-id": "request-1",
            },
            "data": {
                "athlete": {
                    "name": "Athlete Name",
                    "email": "athlete@example.com",
                    "injuries": "shoulder pain",
                },
                "prompt": "raw planner prompt",
            },
        },
        "extra": {
            "programme": "generated programme contents",
            "safe_value": "kept",
        },
    }

    scrubbed = scrub_sentry_event(event)

    assert scrubbed["request"]["headers"]["authorization"] == "[Filtered]"
    assert scrubbed["request"]["headers"]["cookie"] == "[Filtered]"
    assert scrubbed["request"]["headers"]["x-request-id"] == "request-1"
    assert "data" not in scrubbed["request"]
    assert scrubbed["extra"]["programme"] == "[Filtered]"
    assert scrubbed["extra"]["safe_value"] == "kept"


def test_worker_errors_exclude_exception_text_and_request_data():
    raw = {
        "message": "private text",
        "request": {"query_string": "private query"},
        "breadcrumbs": {"values": [{"message": "private breadcrumb"}]},
        "contexts": {"trace": {"trace_id": "test-trace", "data": {"input": "private trace data"}}},
        "exception": {"values": [{
            "type": "ValueError",
            "value": "private user input",
            "stacktrace": {"frames": [{
                "filename": "api/generation/orchestrator.py",
                "function": "run_generation_job",
                "lineno": 10,
                "context_line": "private source snippet",
                "vars": {"payload": "private variables"},
            }]},
        }]},
    }

    assert scrub_worker_error(raw, {}) == {
        "contexts": {"trace": {"trace_id": "test-trace"}},
        "exception": {"values": [{
            "type": "ValueError",
            "stacktrace": {"frames": [{
                "filename": "api/generation/orchestrator.py",
                "function": "run_generation_job",
                "lineno": 10,
            }]},
        }]},
    }
    assert scrub_worker_error({"message": "private log record"}, {}) is None


def test_sentry_debug_route_is_disabled_by_default(monkeypatch):
    monkeypatch.delenv("ENABLE_SENTRY_DEBUG_ROUTE", raising=False)
    app = create_app(
        store=FakeStore(),
        auth_service=FakeAuthService({}),
        stage2_automator=FakeStage2Automator(),
    )
    client = TestClient(app, raise_server_exceptions=False)

    response = client.get("/sentry-debug")

    assert response.status_code == 404


def test_sentry_debug_route_can_be_enabled(monkeypatch):
    monkeypatch.setenv("ENABLE_SENTRY_DEBUG_ROUTE", "true")
    app = create_app(
        store=FakeStore(),
        auth_service=FakeAuthService({}),
        stage2_automator=FakeStage2Automator(),
    )
    client = TestClient(app, raise_server_exceptions=False)

    response = client.get("/sentry-debug")

    assert response.status_code == 500
    assert response.json()["detail"] == "Internal server error"


@pytest.fixture
def captured_transactions(monkeypatch):
    envelopes = []

    class Recorder(Transport):
        def capture_envelope(self, envelope):
            envelopes.append(envelope)

    def transactions():
        return [
            dict(item.payload.json, envelope_trace=envelope.headers.get("trace"))
            for envelope in envelopes for item in envelope.items if item.type == "transaction"
        ]

    original_client = sentry_sdk.get_client()
    original_init = sentry_sdk.init
    monkeypatch.setattr(sentry_sdk, "init", lambda **options: original_init(**options, transport=Recorder))
    monkeypatch.setenv("SENTRY_DSN", "https://public@example.org/1")
    monkeypatch.setenv("UNLXCK_SENTRY_BETA_TRACING", "1")
    init_sentry(enable_logs=False)
    try:
        yield transactions
    finally:
        sentry_sdk.get_global_scope().set_client(original_client)


def test_api_trace_cors_and_server_timing(monkeypatch, captured_transactions):
    calls = []
    approved = "http://localhost:3000"
    monkeypatch.setenv("APP_CORS_ORIGINS", approved)
    monkeypatch.setenv("SUPABASE_URL", "https://fixture.supabase.co")
    client, store, _ = _build_client()

    def fake_rpc(request):
        calls.append(request.headers["sentry-trace"])
        return httpx.Response(200, json=[])

    def read_status(_athlete_id):
        server_timing.record("auth", 1, "local")
        with DiagnosticHttpClient(transport=httpx.MockTransport(fake_rpc)) as db:
            db.post("https://fixture.supabase.co/rest/v1/rpc/get_latest_generation_job_status_v2?email=private")
        return None

    monkeypatch.setattr(store, "get_latest_generation_job_status", read_status)
    endpoint = "/api/generation-jobs/latest"
    preflight = client.options(endpoint, headers={
        "Origin": approved,
        "Access-Control-Request-Method": "GET",
        "Access-Control-Request-Headers": "authorization,sentry-trace,baggage",
    })
    assert preflight.status_code == 200
    assert {"authorization", "sentry-trace", "baggage"} <= set(
        preflight.headers["access-control-allow-headers"].replace(" ", "").split(",")
    )
    trace_id = "1234567890abcdef" * 2
    parent = "9876543210abcdef"
    response = client.get(endpoint, headers={
        "Origin": approved,
        "Authorization": "Bearer athlete-token",
        "sentry-trace": f"{trace_id}-{parent}-1",
        "baggage": f"sentry-trace_id={trace_id},sentry-sampled=true",
    })
    assert response.status_code == 200
    assert response.headers["timing-allow-origin"] == approved
    assert {"app", "auth", "db", "profile"} <= {
        part.strip().split(";")[0] for part in response.headers["server-timing"].split(",")
    }
    transaction = next(
        event for event in captured_transactions() if event["contexts"]["trace"]["trace_id"] == trace_id
    )
    assert transaction["contexts"]["trace"]["parent_span_id"] == parent
    assert transaction["tags"]["request_id"] == response.headers["x-request-id"]
    assert transaction["contexts"]["trace"]["data"]["app_ms"] >= 0
    assert {"auth.resolve_user", "profile.ensure", "supabase.generation_status"} <= {
        span["op"] for span in transaction["spans"]
    }
    assert "private" not in repr(transaction)
    assert calls[0].startswith(trace_id + "-")
    denied = client.get(endpoint, headers={
        "Origin": "https://unapproved.example",
        "Authorization": "Bearer athlete-token",
        "sentry-trace": f"{trace_id}-{parent}-0",
    })
    assert "timing-allow-origin" not in denied.headers
    assert calls[1].endswith("-0")
    assert len([e for e in captured_transactions() if e["contexts"]["trace"]["trace_id"] == trace_id]) == 1


def test_generation_worker_continues_stored_trace(monkeypatch, captured_transactions):
    store = FakeStore()
    seed_default_profiles(store)
    trace_id = "0123456789abcdef" * 2
    parent = "0123456789abcdef"
    store.generation_jobs["job-1"] = {
        "id": "job-1",
        "athlete_id": "athlete-1",
        "status": "queued",
        "source": "admin_latest_intake",
        "created_at": (datetime.now(timezone.utc) - timedelta(seconds=3)).isoformat(),
        "sentry_trace": f"{trace_id}-{parent}-1",
        "sentry_baggage": f"sentry-trace_id={trace_id},sentry-sampled=true,sentry-sample_rate=0.1,sentry-sample_rand=0.075",
        "request_payload": _build_request().model_dump(mode="json"),
        "intake_id": None,
    }
    original_claim = store.claim_generation_job_start

    def claim(job_id):
        server_timing.record("db", 5)
        return original_claim(job_id)

    monkeypatch.setattr(store, "claim_generation_job_start", claim)
    timings, token = server_timing.begin()
    try:
        asyncio.run(orchestrator.run_generation_job(
            job_id="job-1", store=store, planner_fn=lambda _: {}, stage2=FakeStage2Automator(), active_tasks=set(),
        ))
        assert timings.header_value() == ""
    finally:
        server_timing.end(token)
    transaction = next(e for e in captured_transactions() if e["transaction"] == "generation.job")
    assert transaction["contexts"]["trace"]["trace_id"] == trace_id
    assert transaction["contexts"]["trace"]["parent_span_id"] == parent
    assert transaction["contexts"]["trace"]["status"] == "internal_error"
    assert float(transaction["envelope_trace"]["sample_rand"]) == 0.075
    assert [s["op"] for s in transaction["spans"]] == ["generation.queue_wait"]
    assert "job-1" not in repr(transaction)
