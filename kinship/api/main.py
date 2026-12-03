"""FastAPI application: lifespan wiring, middleware, routers, and ``/health``.

Spec: .kiro/specs/api-backend/design.md, section 2. ``create_app`` builds the app without doing I/O;
the lifespan builds the ``ApiRuntime`` (memory backend, API store, async checkpointer, turn
manager, scheduler, tracer) inside one ``AsyncExitStack`` and tears it down in reverse order:
scheduler, running turns (grace period, then cancel), tracer flush, checkpointer, databases.
Tests pass their own ``runtime_factory`` to inject fakes.

Run with ``make api`` (uvicorn on 127.0.0.1:8000).
"""

from __future__ import annotations

from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import AsyncExitStack, asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import SecretStr

from kinship.api.config import ApiSettings
from kinship.api.deps import ApiRuntime, RuntimeHolder
from kinship.api.middleware import (
    RequestContextMiddleware,
    TokenBucketLimiter,
    install_error_handlers,
)
from kinship.api.routes import (
    admin,
    audit,
    auth,
    citations,
    hitl,
    ops,
    reflections,
    streams,
    subjects,
    turns,
    webhooks,
)
from kinship.api.runtime import TurnBroker, TurnManager, make_llm
from kinship.api.schemas import HealthOut
from kinship.api.security import JwtVerifier
from kinship.api.store import ApiStore
from kinship.config import Settings
from kinship.log import get_logger
from kinship.skeleton.checkpoint import open_checkpointer
from kinship.skeleton.contracts import ScheduledWake
from kinship.skeleton.hooks.loader import HookConfig
from kinship.skeleton.memory.database import Database
from kinship.skeleton.memory.factory import make_memory_backend
from kinship.skeleton.observability import sentry
from kinship.skeleton.observability.langfuse import GraphTracer, NoopTracer, make_tracer
from kinship.skeleton.observability.logging import configure_logging
from kinship.skeleton.observability.metrics import KinshipMetrics
from kinship.skeleton.scheduler import Scheduler
from kinship.skeleton.tools.factory import make_real_registry
from kinship.skeleton.types import SubjectId, SystemClock

log = get_logger(__name__)

RuntimeFactory = Callable[[ApiSettings, AsyncExitStack], Awaitable[ApiRuntime]]
API_VERSION = "0.6.0"
ALLOWED_METHODS = ("GET", "POST", "PATCH", "OPTIONS")
ALLOWED_HEADERS = (
    "Authorization",
    "Content-Type",
    "X-CSRF-Token",
    "X-Request-ID",
    "Idempotency-Key",
    "Last-Event-ID",
)


def _secret(value: SecretStr | None) -> str | None:
    return None if value is None else value.get_secret_value()


async def build_runtime(settings: ApiSettings, stack: AsyncExitStack) -> ApiRuntime:
    """Production wiring from environment settings."""
    core = Settings()
    clock = SystemClock()
    if sentry.init_sentry(
        dsn=_secret(settings.sentry_dsn),
        environment=settings.kinship_env,
        release=settings.kinship_release,
        traces_sample_rate=settings.sentry_traces_sample_rate,
    ):
        stack.callback(sentry.flush)
    tracer = make_tracer(
        public_key=_secret(settings.langfuse_public_key),
        secret_key=_secret(settings.langfuse_secret_key),
        host=settings.langfuse_host,
        environment=settings.kinship_env,
        release=settings.kinship_release,
    )
    stack.callback(tracer.flush)
    metrics = KinshipMetrics()
    # Langfuse and Sentry are optional; without keys, tracing and error reporting are off.
    disabled = [
        name
        for name, value in (
            ("langfuse", settings.langfuse_public_key and settings.langfuse_secret_key),
            ("sentry", settings.sentry_dsn),
        )
        if not value
    ]
    if disabled:
        log.warning("observability_disabled", backends=disabled, env=settings.kinship_env)
    memory = make_memory_backend(core, clock=clock)
    stack.push_async_callback(memory.close)
    api_db = Database(core.database_url, echo=core.database_echo)
    stack.push_async_callback(api_db.dispose)
    store = ApiStore(api_db, clock)
    interrupted = await store.fail_interrupted_turns()
    if interrupted:
        log.warning("turns_failed_after_restart", count=interrupted)
    saver = await stack.enter_async_context(open_checkpointer(core))
    llm = make_llm(
        env=settings.kinship_env,
        anthropic_key=_secret(settings.anthropic_api_key),
        anthropic_model=settings.anthropic_model,
        openai_key=_secret(settings.openai_api_key),
        openai_model=settings.openai_model,
    )
    turn_manager = TurnManager(
        store=store,
        memory=memory,
        tools=make_real_registry(memory),
        llm=llm,
        clock=clock,
        checkpointer=saver,
        broker=TurnBroker(
            max_events=settings.turn_event_buffer,
            retention_seconds=settings.turn_retention_seconds,
        ),
        require_hitl=settings.hitl_all_deliveries,
        tracer=tracer,
        metrics=metrics,
    )
    stack.push_async_callback(turn_manager.shutdown, settings.shutdown_grace_seconds)

    scheduler = (
        make_scheduler(settings, store, turn_manager) if settings.scheduler_enabled else None
    )
    if scheduler is not None:
        scheduler.register()
        scheduler.start()
        stack.callback(scheduler.shutdown)
    return ApiRuntime(
        settings=settings,
        memory=memory,
        store=store,
        turns=turn_manager,
        jwt=JwtVerifier(settings),
        limiter=TokenBucketLimiter(settings.rate_limit, enabled=settings.rate_limit_enabled),
        tracer=tracer,
        metrics=metrics,
        clock=clock,
        scheduler=scheduler,
    )


def make_scheduler(settings: ApiSettings, store: ApiStore, turn_manager: TurnManager) -> Scheduler:
    """A scheduler whose wakes become ordinary graph turns on the web channel."""

    async def enqueue(wake: ScheduledWake) -> None:
        await turn_manager.start(
            inbound=wake,
            channel="web",
            origin="scheduler",
            user_sub=None,
            idempotency_key=wake.idempotency_key,
            defer_if_busy=True,
        )

    async def subjects_for(hook: HookConfig) -> list[SubjectId]:
        return await store.subject_ids_for_app(hook.target.app)

    return Scheduler(
        enqueue, jobstore_url=settings.scheduler_jobstore_url, subject_provider=subjects_for
    )


def create_app(
    settings: ApiSettings | None = None,
    *,
    runtime_factory: RuntimeFactory | None = None,
) -> FastAPI:
    """Build the FastAPI app. No I/O happens until the lifespan starts."""
    api_settings = settings or ApiSettings()
    factory = runtime_factory or build_runtime
    holder = RuntimeHolder()
    fallback_tracer = NoopTracer()

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncGenerator[None]:
        async with AsyncExitStack() as stack:
            holder.runtime = await factory(api_settings, stack)
            log.info(
                "api_started",
                env=api_settings.kinship_env,
                auth_configured=holder.runtime.jwt.configured,
                tracing=holder.runtime.tracer.backend,
                scheduler=holder.runtime.scheduler is not None,
            )
            try:
                yield
            finally:
                holder.runtime = None
                log.info("api_stopping")

    def tracer() -> GraphTracer:
        return holder.runtime.tracer if holder.runtime is not None else fallback_tracer

    is_prod = api_settings.kinship_env == "prod"
    app = FastAPI(
        title="KINSHIP API",
        version=API_VERSION,
        lifespan=lifespan,
        docs_url=None if is_prod else "/docs",
        redoc_url=None,
        openapi_url=None if is_prod else "/openapi.json",
    )
    app.state.runtime_holder = holder
    install_error_handlers(app)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(api_settings.cors_origins),
        allow_credentials=True,
        allow_methods=list(ALLOWED_METHODS),
        allow_headers=list(ALLOWED_HEADERS),
        expose_headers=["X-Request-ID", "Retry-After"],
        max_age=600,
    )
    app.add_middleware(RequestContextMiddleware, tracer=tracer)
    for module in (
        auth,
        subjects,
        turns,
        streams,
        hitl,
        reflections,
        audit,
        citations,
        webhooks,
        admin,
        ops,
    ):
        app.include_router(module.router)

    @app.get("/health", response_model=HealthOut, tags=["health"], summary="Liveness")
    async def health() -> HealthOut:
        return HealthOut(status="ok", env=api_settings.kinship_env)

    return app


def _default_app() -> FastAPI:
    configure_logging(Settings())
    return create_app()


app = _default_app()
