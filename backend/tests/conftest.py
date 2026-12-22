"""Tests run against a separate database, <dev db name>_test, created on first use.

The database URL must be set before app modules import, because the engine is built at import time.
"""

import os

from sqlalchemy.engine import make_url

from app.core.config import get_settings

_dev_url = make_url(get_settings().database_url)
_test_url = _dev_url.set(database=f"{_dev_url.database}_test")
os.environ["DATABASE_URL"] = _test_url.render_as_string(hide_password=False)
get_settings.cache_clear()

import asyncio  # noqa: E402

import httpx  # noqa: E402
import psycopg  # noqa: E402
import pytest  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.db.models import Base  # noqa: E402
from app.db.session import engine  # noqa: E402
from app.main import app  # noqa: E402


def _ensure_test_database() -> None:
    admin = _dev_url.set(drivername="postgresql").render_as_string(hide_password=False)
    with psycopg.connect(admin, autocommit=True) as conn:
        exists = conn.execute(
            "SELECT 1 FROM pg_database WHERE datname = %s", (_test_url.database,)
        ).fetchone()
        if not exists:
            conn.execute(f'CREATE DATABASE "{_test_url.database}"')


@pytest.fixture(scope="session", autouse=True)
async def _schema():
    _ensure_test_database()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    yield
    await engine.dispose()


@pytest.fixture(autouse=True)
async def _clean_users():
    yield
    async with engine.begin() as conn:
        await conn.execute(text("TRUNCATE users CASCADE"))


@pytest.fixture(scope="session")
async def client(_schema):
    # The MCP session manager's task group must be entered and exited in the same task,
    # and pytest-asyncio tears fixtures down in a different one, so the lifespan runs in its own task.
    started, stop = asyncio.Event(), asyncio.Event()

    async def run_lifespan() -> None:
        async with app.router.lifespan_context(app):
            started.set()
            await stop.wait()

    task = asyncio.create_task(run_lifespan())
    await started.wait()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://localhost") as c:
        yield c
    stop.set()
    await task
