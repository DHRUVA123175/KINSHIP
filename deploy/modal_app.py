# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false
# Modal 1.6 decorators and image.imports() are only partly typed.
"""Modal deployment of the KINSHIP FastAPI backend (primary target). No Dockerfile.

Spec: .kiro/specs/deployment/requirements.md, section 1. Deploy with ``make deploy-backend``
(``modal deploy deploy/modal_app.py``), or everything at once with ``make deploy``.

* Secrets come only from the Modal secret ``kinship-prod`` (one per Modal environment: the
  ``staging`` and ``main`` environments each hold their own). Nothing secret is in this file.
* The image is built from ``pyproject.toml`` and ``uv.lock`` (``uv sync --frozen``), plus the
  Tesseract binary for OCR and the MiniLM embedding model baked in at build time.
* ``min_containers=0`` scales to zero. Memory snapshots capture the imported application, so a
  warm restore skips Python imports and model loading; the target is under 3 s to first byte.
* ``max_containers=1``: live SSE buffers and the rate limiter are per process (api-backend
  design, section 6), so one container serves the API until a shared broker exists. Concurrency
  inside it is async (``@modal.concurrent``).
* Cron hooks run in ``run_due_hooks`` every 15 minutes instead of an in-process scheduler, since
  a scale-to-zero container cannot own a schedule.
"""

from __future__ import annotations

from pathlib import Path

import modal

ROOT = Path(__file__).resolve().parent.parent
APP_NAME = "kinship-api"
SECRET_NAME = "kinship-prod"  # noqa: S105 - the name of a Modal secret, not a secret
REMOTE_ROOT = "/root/app"

# Runtime settings that are not secret. Everything secret (DATABASE_URL, JWT_SECRET, provider
# keys, SENTRY_DSN, LANGFUSE_*, TWILIO_*, AFRICAS_TALKING_*, CONTACT_HASH_KEY, METRICS_TOKEN,
# CORS_ORIGINS, JWT_ISSUER, PUBLIC_WEBHOOK_BASE_URL) is in the Modal secret.
RUNTIME_ENV = {
    "KINSHIP_ENV": "prod",
    "LOG_FORMAT": "json",
    "VECTOR_BACKEND": "pgvector",
    "SCHEDULER_ENABLED": "false",
    "PYTHONPATH": REMOTE_ROOT,
    "PYTHONUNBUFFERED": "1",
}
_IGNORE = ["**/__pycache__", "**/*.pyc", "**/.pytest_cache", "**/.hypothesis"]


def _download_models() -> None:
    """Bake the ONNX MiniLM model into the image so containers never download it."""
    import asyncio  # noqa: PLC0415 - runs inside the image build

    from kinship.skeleton.memory.episodic import MiniLMEmbedder  # noqa: PLC0415

    asyncio.run(MiniLMEmbedder().embed(["warm-up"]))


image = (
    modal.Image.debian_slim(python_version="3.12")
    .apt_install("tesseract-ocr")
    .uv_sync(uv_project_dir=str(ROOT), frozen=True)
    .env(RUNTIME_ENV)
    .add_local_dir(ROOT / "kinship", f"{REMOTE_ROOT}/kinship", copy=True, ignore=_IGNORE)
    .run_function(_download_models)
    .add_local_dir(ROOT / ".kiro" / "steering", f"{REMOTE_ROOT}/.kiro/steering", copy=True)
    .workdir(REMOTE_ROOT)
)

app = modal.App(APP_NAME, image=image)
secrets = [modal.Secret.from_name(SECRET_NAME)]

with image.imports():
    from kinship.api.main import create_app
    from kinship.config import Settings
    from kinship.skeleton.observability.logging import configure_logging


@app.function(
    secrets=secrets,
    min_containers=0,
    max_containers=1,
    scaledown_window=300,
    timeout=3600,
    enable_memory_snapshot=True,
)
@modal.concurrent(max_inputs=200)
@modal.asgi_app(label=APP_NAME)
def api() -> object:
    """The ASGI app. ``create_app`` does no I/O; the lifespan opens databases per container."""
    configure_logging(Settings())
    return create_app()


@app.function(secrets=secrets, schedule=modal.Period(minutes=15), timeout=1800, max_containers=1)
async def run_due_hooks() -> int:
    """Fire the cron hooks due in the last 15 minutes and run their turns to completion."""
    from datetime import timedelta  # noqa: PLC0415

    from kinship.api.cron import run_due_hooks as fire  # noqa: PLC0415

    configure_logging(Settings())
    return await fire(timedelta(minutes=15))
