"""FastAPI dependency providers (settings, memory backend, graph handle, authenticated principal).

Providers are plain async functions consumed through ``fastapi.Depends`` so tests can override
them with ``app.dependency_overrides``. They are implemented together with the API layer; the
contracts they return are defined in ``.kiro/specs/skeleton-contract.md``.
"""
