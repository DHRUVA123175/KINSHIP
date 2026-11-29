"""Phase 8 observability: spans for every node and tool call, Langfuse export, Sentry, metrics.

The Langfuse and Sentry tests use the real SDKs against local capture servers on 127.0.0.1, so
the export path (OTLP protobuf to ``/api/public/otel/v1/traces``, Sentry envelopes to
``/api/<project>/envelope/``) is exercised without network access or real credentials.
"""

from __future__ import annotations

import gzip
import json
import threading
import zlib
from collections.abc import Generator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import sentry_sdk
from langfuse import Langfuse
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest
from pydantic import SecretStr

from kinship.skeleton.observability import sentry
from kinship.skeleton.observability.langfuse import LangfuseTracer
from kinship.skeleton.testing import InMemoryToolRegistry
from kinship.skeleton.testing.tracing import RecordingTracer
from tests.integration.api_harness import api_harness, bearer

QUESTION = "Does Medicare cover her?"
GRAPH_NODES = {
    "inbound_event_router",
    "subject_loader",
    "intent_classifier",
    "planner",
    "executor",
    "aggregator",
    "citation_builder",
    "hitl_gate",
    "channel_adapter",
    "audit_emitter",
    "memory_writer",
}


@contextmanager
def capture_server() -> Generator[tuple[str, list[tuple[str, bytes]]]]:
    """A local HTTP server that records every POST (path, decompressed body)."""
    received: list[tuple[str, bytes]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = self.rfile.read(int(self.headers.get("content-length", "0")))
            encoding = self.headers.get("content-encoding", "")
            if encoding == "gzip":
                body = gzip.decompress(body)
            elif encoding == "deflate":
                body = zlib.decompress(body)
            received.append((self.path, body))
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.end_headers()
            self.wfile.write(b"{}")

        def log_message(self, format: str, *args: object) -> None:
            del format, args

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}", received
    finally:
        server.shutdown()
        server.server_close()


def _sentry_events(received: list[tuple[str, bytes]]) -> list[dict[str, Any]]:
    return [
        json.loads(line)
        for path, body in received
        if path.endswith("/envelope/")
        for line in body.split(b"\n")
        if line.startswith(b"{") and b'"exception"' in line
    ]


async def test_every_node_and_tool_call_is_traced(db_url: str, tmp_path: Path) -> None:
    tracer = RecordingTracer()
    async with api_harness(db_url, tmp_path, tracer=tracer) as api:
        subject_id = await api.create_subject("user-a")
        turn_id = (await api.start_turn(subject_id, text=QUESTION)).json()["turn_id"]
        await api.stream(turn_id)
    roots = [s for s in tracer.spans if s.kind == "agent"]
    assert len(roots) == 1
    root = roots[0]
    assert root.metadata["turn_id"] == turn_id
    assert root.metadata["session_id"] == subject_id
    assert root.metadata["user_id"] == "user-a"
    nodes = {s.metadata["node"] for s in tracer.spans if s.kind == "chain"}
    assert nodes >= GRAPH_NODES, GRAPH_NODES - nodes
    tools = [s for s in tracer.spans if s.kind == "tool"]
    assert tools, "the benefits worker calls tools"
    assert all(s.metadata.get("status") == "ok" and s.metadata.get("tool_call_id") for s in tools)
    assert all(s.parent == "node.executor" for s in tools)
    # Privacy: no span carries free text.
    assert QUESTION not in json.dumps([s.metadata for s in tracer.spans])


def _span_names(bodies: list[tuple[str, bytes]]) -> list[str]:
    names: list[str] = []
    for path, body in bodies:
        if path.endswith("/api/public/otel/v1/traces"):
            request = ExportTraceServiceRequest()
            request.ParseFromString(body)
            for resource in request.resource_spans:
                for scope in resource.scope_spans:
                    names.extend(span.name for span in scope.spans)
    return names


async def test_langfuse_sdk_exports_the_turn_trace(db_url: str, tmp_path: Path) -> None:
    with capture_server() as (url, received):
        client = Langfuse(
            public_key="pk-lf-synthetic",
            secret_key="sk-lf-synthetic",  # noqa: S106 - synthetic, sent only to the local server
            host=url,
            environment="test",
        )
        async with api_harness(db_url, tmp_path, tracer=LangfuseTracer(client)) as api:
            subject_id = await api.create_subject("user-a")
            turn_id = (await api.start_turn(subject_id, text=QUESTION)).json()["turn_id"]
            await api.stream(turn_id)
        client.flush()
        client.shutdown()
        names = _span_names(received)
    assert "turn.a_family_caregiver" in names
    assert {f"node.{n}" for n in GRAPH_NODES} <= set(names)
    assert any(name.startswith("tool.") for name in names)


async def test_sentry_captures_the_deliberate_exception_with_ids(
    db_url: str, tmp_path: Path
) -> None:
    with capture_server() as (url, received):
        host = url.removeprefix("http://")
        sentry.init_sentry(dsn=f"http://publickey@{host}/42", environment="test", release="t")
        try:
            async with api_harness(db_url, tmp_path) as api:
                admin = bearer("admin-1", ["admin"])
                response = await api.client.post("/v1/admin/diagnostics/sentry", headers=admin)
                assert response.status_code == 500
                request_id = response.json()["error"]["request_id"]
                assert "deliberate" not in response.text
            sentry.flush()
        finally:
            sentry_sdk.get_client().close()
        events = _sentry_events(received)
    assert events, "no Sentry event received"
    event = events[0]
    assert event["exception"]["values"][-1]["type"] == "SentryDiagnosticError"
    assert event["exception"]["values"][-1]["value"] == ""  # message scrubbed
    assert event["tags"]["user_id"] == "admin-1"
    assert event["tags"]["request_id"] == request_id
    assert "headers" not in event.get("request", {})


async def test_sentry_tags_a_failed_turn_with_subject_turn_user_and_app(
    db_url: str, tmp_path: Path
) -> None:
    with capture_server() as (url, received):
        host = url.removeprefix("http://")
        sentry.init_sentry(dsn=f"http://publickey@{host}/42", environment="test", release="t")
        try:
            # No tools registered: the worker's first tool call fails and the turn fails.
            async with api_harness(db_url, tmp_path, tools=InMemoryToolRegistry([])) as api:
                subject_id = await api.create_subject("user-a")
                turn_id = (await api.start_turn(subject_id, text=QUESTION)).json()["turn_id"]
                assert (await api.wait_turn(turn_id)).status == "failed"
            sentry.flush()
        finally:
            sentry_sdk.get_client().close()
        tags = [event["tags"] for event in _sentry_events(received)]
    assert any(
        t.get("subject_id") == subject_id
        and t.get("turn_id") == turn_id
        and t.get("user_id") == "user-a"
        and t.get("app_id") == "a_family_caregiver"
        for t in tags
    ), tags


async def test_metrics_endpoint_requires_its_token(db_url: str, tmp_path: Path) -> None:
    token = "synthetic-metrics-token"  # noqa: S105 - synthetic
    async with api_harness(db_url, tmp_path, metrics_token=SecretStr(token)) as api:
        subject_id = await api.create_subject("user-a")
        turn_id = (await api.start_turn(subject_id, text=QUESTION)).json()["turn_id"]
        await api.stream(turn_id)
        assert (await api.client.get("/metrics")).status_code == 404
        response = await api.client.get("/metrics", headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 200
        body = response.text
    started = 'kinship_turns_started_total{app="a_family_caregiver",channel="web",origin="api"} 1.0'
    worker = (
        'kinship_worker_runs_total{app="a_family_caregiver",outcome="ok",worker="benefits_nav"} 1.0'
    )
    assert started in body
    assert worker in body
    assert "kinship_citation_coverage_ratio" in body
    assert subject_id not in body


async def test_metrics_endpoint_is_off_without_a_token(db_url: str, tmp_path: Path) -> None:
    async with api_harness(db_url, tmp_path) as api:
        response = await api.client.get("/metrics", headers={"Authorization": "Bearer x"})
        assert response.status_code == 404
