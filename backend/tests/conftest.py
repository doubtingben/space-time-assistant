"""Pytest fixtures for Space-Time Assistant backend tests."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

# Configure fast isolated test settings before importing app modules
os.environ["STA_ENV"] = "test"
os.environ["STA_API_TOKEN"] = "test-secret-token"
os.environ["STA_LLM_PROVIDER"] = "mock"
os.environ["STA_ROUTING_PROVIDER"] = "heuristic"
os.environ["STA_ENABLE_WORKERS"] = "false"

from sta.config import get_settings
from sta.db import Base, get_engine, get_session_factory, reset_engine
from sta.main import create_app


@pytest_asyncio.fixture
async def db_session(tmp_path) -> AsyncIterator[AsyncSession]:
    db_file = tmp_path / "sta_test.db"
    os.environ["STA_DATABASE_URL"] = f"sqlite+aiosqlite:///{db_file}"
    get_settings.cache_clear()
    reset_engine()

    import sta.models  # noqa: F401

    engine = get_engine()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    factory = get_session_factory()
    async with factory() as session:
        yield session

    await engine.dispose()
    reset_engine()


@pytest_asyncio.fixture
async def api_client(tmp_path) -> AsyncIterator[AsyncClient]:
    db_file = tmp_path / "sta_api_test.db"
    os.environ["STA_DATABASE_URL"] = f"sqlite+aiosqlite:///{db_file}"
    get_settings.cache_clear()
    reset_engine()

    import sta.models  # noqa: F401

    engine = get_engine()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    app = create_app()
    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport,
        base_url="http://testserver",
        headers={"Authorization": "Bearer test-secret-token"},
    ) as client:
        yield client

    await engine.dispose()
    reset_engine()


@pytest.fixture
def auth_headers() -> dict[str, str]:
    return {"Authorization": "Bearer test-secret-token"}
