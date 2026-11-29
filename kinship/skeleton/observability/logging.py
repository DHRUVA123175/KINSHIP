"""structlog configuration: JSON lines in prod, readable console output in dev.

Spec: .kiro/steering/coding-standards.md, section 3; .kiro/specs/observability/requirements.md,
section 4.

``LOG_FORMAT`` chooses the renderer (``KINSHIP_ENV=prod`` forces JSON). Every record gets the
ISO UTC timestamp, level, logger name, and any contextvars bound with
``structlog.contextvars`` (request_id, run_id, subject_id, app_id). ``redact_phi`` runs before
rendering. Records from the standard library (uvicorn, httpx, APScheduler) are routed through the
same processors, so a deployment emits one consistent JSON stream.
"""

from __future__ import annotations

import logging
import sys
from typing import TYPE_CHECKING

import structlog
from structlog.typing import Processor

from kinship.log import redact_phi

if TYPE_CHECKING:
    from kinship.config import Settings

NOISY_LOGGERS = ("httpx", "httpcore", "apscheduler", "chromadb", "urllib3")


def configure_logging(settings: Settings) -> None:
    """Configure structlog and the standard library root logger once at process start."""
    json_output = settings.log_format == "json" or settings.kinship_env == "prod"
    level = logging.getLevelNamesMapping()[settings.log_level]
    shared: list[Processor] = [
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        redact_phi,
    ]
    renderer: Processor = (
        structlog.processors.JSONRenderer()
        if json_output
        else structlog.dev.ConsoleRenderer(colors=sys.stderr.isatty())
    )
    exceptions: list[Processor] = [structlog.processors.dict_tracebacks] if json_output else []
    structlog.configure(
        processors=[
            *shared,
            structlog.processors.StackInfoRenderer(),
            *exceptions,
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.make_filtering_bound_logger(level),
        cache_logger_on_first_use=True,
    )
    handler = logging.StreamHandler()
    handler.setFormatter(
        structlog.stdlib.ProcessorFormatter(
            foreign_pre_chain=shared,
            processors=[structlog.stdlib.ProcessorFormatter.remove_processors_meta, renderer],
        )
    )
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level)
    for name in NOISY_LOGGERS:
        logging.getLogger(name).setLevel(max(level, logging.WARNING))
