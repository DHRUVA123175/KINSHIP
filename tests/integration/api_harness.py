"""Shared harness for the ``test_api_*`` integration tests.

Builds the real FastAPI app with a test ``ApiRuntime``: Alembic-migrated SQLite, the real event log
and derived state, a hashing embedder (no model download), the deterministic mock tool registry
(no network), a stub chat model, and an ``AsyncSqliteSaver`` checkpointer. All secrets below are
synthetic test values and all subject data is synthetic.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncGenerator, Callable, Mapping, Sequence
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast
from uuid import UUID

import httpx
import jwt
from fastapi import FastAPI
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from pydantic import SecretStr

from kinship.api.config import ApiSettings
from kinship.api.deps import ApiRuntime
from kinship.api.main import RuntimeFactory, create_app, make_scheduler
from kinship.api.middleware import TokenBucketLimiter
from kinship.api.runtime import TurnBroker, TurnManager
from kinship.api.security import JwtVerifier
from kinship.api.store import ApiStore, TurnRecord
from kinship.apps.worker_support import make_mock_tool_registry
from kinship.skeleton.contracts import ToolRegistry
from kinship.skeleton.memory.backend import KinshipMemory
from kinship.skeleton.memory.database import Database
from kinship.skeleton.memory.derived_state import DerivedStateStore
from kinship.skeleton.memory.episodic import ChromaVectorStore, EpisodicStore
from kinship.skeleton.memory.event_log import EventLog
from kinship.skeleton.observability.langfuse import GraphTracer, NoopTracer
from kinship.skeleton.observability.metrics import KinshipMetrics
from kinship.skeleton.types import SystemClock
from tests.support import HashingEmbedder

# Synthetic values for tests only; they protect nothing.
TEST_JWT_SECRET = "synthetic-test-only-jwt-secret-0123456789abcdef"  # noqa: S105 - synthetic
TEST_ISSUER = "https://auth.kinship.test"
TEST_AUDIENCE = "kinship-api"
TEST_ORIGIN = "https://app.kinship.test"
TEST_BASE_URL = "https://api.kinship.test"
TEST_TWILIO_TOKEN = "synthetic-twilio-auth-token"  # noqa: S105 - synthetic
TEST_AT_SECRET = "synthetic-africas-talking-secret"  # noqa: S105 - synthetic
TEST_CONTACT_KEY = "synthetic-contact-hash-key-0123456789"
TERMINAL = ("completed", "failed", "paused")


def make_settings(**overrides: object) -> ApiSettings:
    values: dict[str, object] = {
        "kinship_env": "test",
        "jwt_secret": SecretStr(TEST_JWT_SECRET),
        "jwt_issuer": TEST_ISSUER,
        "jwt_audience": TEST_AUDIENCE,
        "cors_origins": (TEST_ORIGIN,),
        "twilio_auth_token": SecretStr(TEST_TWILIO_TOKEN),
        "africas_talking_webhook_secret": SecretStr(TEST_AT_SECRET),
        "public_webhook_base_url": TEST_BASE_URL,
        "contact_hash_key": SecretStr(TEST_CONTACT_KEY),
        "langfuse_public_key": None,
        "langfuse_secret_key": None,
        "anthropic_api_key": None,
        "openai_api_key": None,
        "scheduler_enabled": False,
        "ussd_reply_timeout_seconds": 15.0,
    }
    values.update(overrides)
    return ApiSettings(_env_file=None, **values)  # pyright: ignore[reportCallIssue]  # pydantic-settings init kwargs


def mint_token(
    sub: str = "user-a",
    roles: Sequence[str] = ("caregiver",),
    *,
    secret: str = TEST_JWT_SECRET,
    lifetime: int = 900,
    **claims: object,
) -> str:
    now = int(time.time())
    payload: dict[str, object] = {
        "sub": sub,
        "roles": list(roles),
        "iss": TEST_ISSUER,
        "aud": TEST_AUDIENCE,
        "iat": now,
        "exp": now + lifetime,
        "jti": f"jti-{sub}-{time.time_ns()}",
    }
    payload.update(claims)
    return jwt.encode(
        {k: v for k, v in payload.items() if v is not None}, secret, algorithm="HS256"
    )


def bearer(sub: str = "user-a", roles: Sequence[str] = ("caregiver",)) -> dict[str, str]:
    return {"Authorization": f"Bearer {mint_token(sub, roles)}"}


@dataclass
class SseEvent:
    id: int
    event: str
    data: dict[str, Any]


def parse_sse(body: str) -> list[SseEvent]:
    events: list[SseEvent] = []
    for block in body.replace("\r\n", "\n").split("\n\n"):
        fields: dict[str, str] = {}
        for line in block.split("\n"):
            if not line or line.startswith(":"):
                continue
            key, _, value = line.partition(":")
            fields[key] = value.removeprefix(" ")
        if "event" in fields:
            events.append(
                SseEvent(
                    id=int(fields.get("id", "0")),
                    event=fields["event"],
                    data=cast("dict[str, Any]", json.loads(fields.get("data", "{}"))),
                )
            )
    return events


@dataclass
class ApiHarness:
    app: FastAPI
    client: httpx.AsyncClient
    runtime: ApiRuntime
    settings: ApiSettings

    async def create_subject(
        self,
        sub: str = "user-a",
        *,
        app_id: str = "a_family_caregiver",
        contacts: Sequence[Mapping[str, str]] = (),
    ) -> str:
        response = await self.client.post(
            "/v1/subjects",
            headers=bearer(sub),
            json={
                "app_id": app_id,
                "timezone": "UTC",
                "locale": "en-US",
                "profile": {"synthetic": True},
                "contacts": list(contacts),
            },
        )
        assert response.status_code == 201, response.text
        return str(response.json()["subject_id"])

    async def start_turn(
        self,
        subject_id: str,
        *,
        sub: str = "user-a",
        app: str = "a",
        text: str = "Weekly check-in.",
    ) -> httpx.Response:
        return await self.client.post(
            f"/v1/apps/{app}/subjects/{subject_id}/turns", headers=bearer(sub), json={"text": text}
        )

    async def wait_turn(
        self, turn_id: str, statuses: Sequence[str] = TERMINAL, within: float = 30.0
    ) -> TurnRecord:
        deadline = asyncio.get_running_loop().time() + within
        while True:
            turn = await self.runtime.store.get_turn(UUID(turn_id))
            if turn is not None and turn.status in statuses:
                return turn
            if asyncio.get_running_loop().time() > deadline:
                msg = f"turn {turn_id} did not reach {statuses}"
                raise AssertionError(msg)
            await asyncio.sleep(0.05)

    async def stream(
        self, turn_id: str, *, sub: str = "user-a", last_event_id: int | None = None
    ) -> list[SseEvent]:
        headers = bearer(sub)
        if last_event_id is not None:
            headers["Last-Event-ID"] = str(last_event_id)
        response = await self.client.get(f"/v1/turns/{turn_id}/stream", headers=headers, timeout=60)
        assert response.status_code == 200, response.text
        assert response.headers["content-type"].startswith("text/event-stream")
        return parse_sse(response.text)


def runtime_factory(
    db_url: str,
    tmp_path: Path,
    *,
    require_hitl: bool,
    tracer: GraphTracer | None = None,
    tools: ToolRegistry | None = None,
) -> RuntimeFactory:
    async def build(settings: ApiSettings, stack: AsyncExitStack) -> ApiRuntime:
        clock = SystemClock()
        db = Database(db_url)
        events = EventLog(db, clock)
        memory = KinshipMemory(
            db=db,
            events=events,
            derived=DerivedStateStore(db, events, clock),
            episodic=EpisodicStore(
                HashingEmbedder(), ChromaVectorStore(tmp_path / "chroma", "api_test")
            ),
        )
        stack.push_async_callback(memory.close)
        api_db = Database(db_url)
        stack.push_async_callback(api_db.dispose)
        store = ApiStore(api_db, clock)
        saver = await stack.enter_async_context(
            AsyncSqliteSaver.from_conn_string(str(tmp_path / "api-checkpoints.sqlite"))
        )
        turns = TurnManager(
            store=store,
            memory=memory,
            tools=tools or make_mock_tool_registry(),
            llm=FakeListChatModel(responses=["plan"]),
            clock=clock,
            checkpointer=saver,
            broker=TurnBroker(
                max_events=settings.turn_event_buffer,
                retention_seconds=settings.turn_retention_seconds,
            ),
            require_hitl=require_hitl,
            tracer=tracer or NoopTracer(),
            metrics=KinshipMetrics(),
        )
        stack.push_async_callback(turns.shutdown, 5.0)
        scheduler = None
        if settings.scheduler_enabled:
            scheduler = make_scheduler(settings, store, turns)
            scheduler.register()
        return ApiRuntime(
            settings=settings,
            memory=memory,
            store=store,
            turns=turns,
            jwt=JwtVerifier(settings),
            limiter=TokenBucketLimiter(settings.rate_limit, enabled=settings.rate_limit_enabled),
            tracer=turns.tracer,
            metrics=turns.metrics,
            clock=clock,
            scheduler=scheduler,
        )

    return build


@asynccontextmanager
async def api_harness(
    db_url: str,
    tmp_path: Path,
    *,
    require_hitl: bool = False,
    tracer: GraphTracer | None = None,
    tools: ToolRegistry | None = None,
    extra_routes: Callable[[FastAPI], None] | None = None,
    **settings_overrides: object,
) -> AsyncGenerator[ApiHarness]:
    settings = make_settings(**settings_overrides)
    application = create_app(
        settings,
        runtime_factory=runtime_factory(
            db_url, tmp_path, require_hitl=require_hitl, tracer=tracer, tools=tools
        ),
    )
    if extra_routes is not None:
        extra_routes(application)
    async with application.router.lifespan_context(application):
        holder = application.state.runtime_holder
        runtime = cast("ApiRuntime", holder.runtime)
        transport = httpx.ASGITransport(app=application)
        async with httpx.AsyncClient(transport=transport, base_url=TEST_BASE_URL) as client:
            yield ApiHarness(app=application, client=client, runtime=runtime, settings=settings)
