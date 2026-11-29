---
inclusion: fileMatch
fileMatchPattern: ["**/*.py", "pyproject.toml", "alembic/**", "Makefile"]
---

# Coding Standards

Applies to all Python in this repository. Tooling enforces most of it: `ruff check`,
`ruff format`, `pyright` (strict mode configured in `pyproject.toml`), `pytest`.

## 1. Async everywhere in the agent and API layers

- Nodes, workers, verifiers, channels, tools, and memory methods are `async def`.
- LangGraph checkpointing uses `AsyncSqliteSaver` (dev) or `AsyncPostgresSaver` (prod), opened with
  `async with ... as saver:`. Never import `langgraph.checkpoint.sqlite.SqliteSaver`; the sync saver
  breaks `astream()` at runtime.
- Database access through SQLAlchemy 2 async (`create_async_engine`, `AsyncSession`), drivers
  `aiosqlite` and `psycopg` (async). No sync engines outside Alembic offline mode.
- HTTP through a shared `httpx.AsyncClient` with explicit timeouts. Never `requests`.
- CPU-bound or blocking library calls (OCR, local embedding) go through `asyncio.to_thread`.
- Concurrency with `asyncio.TaskGroup` (structured) rather than bare `gather`, so failures cancel siblings.

Good:

```python
async with asyncio.TaskGroup() as tg:
    tasks = [tg.create_task(run_branch(step)) for step in ready]
results = [t.result() for t in tasks]
```

Bad:

```python
results = [asyncio.run(run_branch(step)) for step in ready]  # blocks, nests loops
```

## 2. Types

- Every public function, method, and attribute is annotated. `pyright` strict must pass with zero
  errors. `# type: ignore` requires a specific rule code and a reason comment.
- Data crossing module boundaries is a Pydantic v2 model, frozen and `extra="forbid"`. No bare dicts.
- `Protocol` for seams (see `.kiro/specs/skeleton-contract/requirements.md`), `NewType` for ids, `StrEnum` for
  closed sets, `Literal` for tiny closed sets in signatures.
- Use `collections.abc` types in signatures (`Sequence`, `Mapping`, `AsyncIterator`).

## 3. Structured logging (structlog)

- Get loggers with `structlog.get_logger(__name__)`. Never `print`, never stdlib `logging` directly.
- Log events are snake_case verbs or nouns with fields, not sentences:
  `log.info("tool_call_finished", tool=name, status=rec.status, duration_ms=ms)`.
- Every node, tool call, verifier verdict, HITL pause/resume, and delivery logs one event with
  `run_id`, `subject_id`, `app_id`, `node` bound via `structlog.contextvars`.
- PHI never appears in log values: log ids and codes. A redaction processor runs before rendering.
- JSON renderer in prod, console renderer in dev, selected by `LOG_FORMAT`.

## 4. Errors

- Raise specific `KinshipError` subclasses. Never `except Exception: pass`.
- Catch broad exceptions only at boundaries (node wrapper, API handler, tool registry), where they
  are logged with `log.exception(...)`, recorded in the audit trail, and converted to a typed outcome.
- Expected negative outcomes are values (`Verdict.FAIL`, `WorkerStatus.INSUFFICIENT_DATA`), not exceptions.
- External calls use explicit timeouts and bounded retries with jitter (`tenacity`-style policy in
  one place); retries only for idempotent operations.

## 5. No magic

- Explicit dependency injection: constructors take their collaborators; no module-level singletons
  except the settings object and loggers.
- No monkeypatching in production code; no metaclass tricks; no dynamic attribute access for
  control flow.
- Configuration comes from `pydantic-settings` reading environment variables (`.env` in dev).
  Secrets never appear in code, logs, test fixtures, or checkpoints.
- Clinical, legal, and threshold values come from the knowledge base, never literals in code.

## 6. Tests

- Every module ships with unit tests. Domain invariants get hypothesis properties (see `.kiro/pbt/`).
- Async tests use `pytest-asyncio` in auto mode. No network in unit tests; inject fakes via protocols.
- Fixtures use synthetic data only.

## 7. Style

- `ruff format` is the formatter; line length 100.
- Module docstring on every module saying what it owns and which spec it implements.
- No TODO comments without a linked issue. No commented-out code. No emojis.
- Small functions with one job; names that say what they return.
