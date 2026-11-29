"""Process settings, read from environment variables (and ``.env`` in development).

Only settings used by implemented modules live here; each phase adds its own. Secrets are
never logged and never given defaults.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal, Self

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from kinship.skeleton.errors import ConfigurationError

ASYNC_SQL_DRIVERS = ("sqlite+aiosqlite://", "postgresql+psycopg://")


class Settings(BaseSettings):
    """KINSHIP runtime configuration."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore", frozen=True)

    kinship_env: Literal["dev", "test", "prod"] = "dev"
    log_format: Literal["console", "json"] = "console"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    database_url: str = "sqlite+aiosqlite:///./var/kinship.sqlite"
    checkpoint_url: str = "sqlite:///./var/checkpoints.sqlite"
    database_echo: bool = False

    vector_backend: Literal["chroma", "pgvector"] = "chroma"
    chroma_path: Path = Path("./chromadb_local")
    chroma_collection: str = Field(default="kinship_episodic", pattern=r"^[a-z0-9_]{3,63}$")
    embedding_model: Literal["all-MiniLM-L6-v2"] = "all-MiniLM-L6-v2"
    embedding_cache_size: int = Field(default=4096, ge=0)

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if not self.database_url.startswith(ASYNC_SQL_DRIVERS):
            msg = f"DATABASE_URL must use an async driver: {', '.join(ASYNC_SQL_DRIVERS)}"
            raise ConfigurationError(msg)
        is_pg = self.database_url.startswith("postgresql+psycopg://")
        if self.vector_backend == "pgvector" and not is_pg:
            msg = "VECTOR_BACKEND=pgvector requires a Postgres DATABASE_URL"
            raise ConfigurationError(msg)
        if self.kinship_env == "prod" and not (is_pg and self.vector_backend == "pgvector"):
            msg = "prod requires Postgres for DATABASE_URL and VECTOR_BACKEND=pgvector"
            raise ConfigurationError(msg)
        return self
