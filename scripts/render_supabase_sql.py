"""Render deploy/supabase.sql from the Alembic migrations (offline mode, Postgres dialect).

The SQL file is a generated artifact for review and for manual bootstrap in the Supabase SQL
editor. Alembic stays the source of truth: deployments run ``alembic upgrade head``.
``--check`` exits 1 when the committed file is out of date (CI runs it).
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUTPUT = ROOT / "deploy" / "supabase.sql"
HEADER = """-- KINSHIP Postgres schema for Supabase. GENERATED FILE, do not edit by hand.
-- Source of truth: alembic/versions/*. Regenerate with: make supabase-sql
-- Deployments apply migrations with `alembic upgrade head` (see .github/workflows/deploy.yml).
-- This file is for review and for bootstrapping a database from the Supabase SQL editor.
-- It contains no data and no secrets.

"""
# Offline rendering needs a Postgres URL for the dialect only; nothing connects to it.
RENDER_URL = "postgresql+psycopg://render@localhost:5432/render"


def render() -> str:
    env = {
        **os.environ,
        "DATABASE_URL": RENDER_URL,
        "KINSHIP_ENV": "dev",
        "VECTOR_BACKEND": "pgvector",
    }
    sql = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head", "--sql"],
        cwd=ROOT,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return HEADER + sql.strip() + "\n"


def main() -> int:
    rendered = render()
    if "--check" in sys.argv:
        current = OUTPUT.read_text(encoding="utf-8") if OUTPUT.exists() else ""
        if current != rendered:
            sys.stderr.write("deploy/supabase.sql is out of date; run `make supabase-sql`\n")
            return 1
        return 0
    OUTPUT.write_text(rendered, encoding="utf-8")
    sys.stdout.write(f"wrote {OUTPUT.relative_to(ROOT)}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
