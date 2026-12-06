import os
from collections.abc import AsyncIterator
from uuid import uuid4

import pytest
import pytest_asyncio
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from sqlalchemy import URL, Connection, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.db import database_url
from app.main import app
from app.services.seed import seed

TEST_PASSWORD = "test-fixture-password-only"
TEST_SECRET = "integration-fixture-secret-is-not-for-production"


def migrate(connection: Connection) -> None:
    config = Config("alembic.ini")
    config.attributes["connection"] = connection
    command.upgrade(config, "head")


@pytest_asyncio.fixture
async def postgres(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[URL]:
    if os.getenv("PICKPLOT_RUN_DB_TESTS") != "1":
        pytest.skip("Set PICKPLOT_RUN_DB_TESTS=1 against a local PostgreSQL server.")
    name = "pickplot_test_" + uuid4().hex
    server_url = database_url()
    admin = create_async_engine(
        server_url.set(database="postgres"),
        isolation_level="AUTOCOMMIT",
        poolclass=NullPool,
    )
    test_url = server_url.set(database=name)
    try:
        async with admin.connect() as connection:
            await connection.execute(text(f'CREATE DATABASE "{name}"'))
        engine = create_async_engine(test_url, poolclass=NullPool)
        try:
            async with engine.begin() as connection:
                await connection.run_sync(migrate)
            async with async_sessionmaker(engine).begin() as session:
                assert await seed(session, TEST_PASSWORD) == [
                    "ecom",
                    "retail",
                    "coldchain",
                ]
                assert await seed(session, TEST_PASSWORD) == []
            monkeypatch.setenv(
                "DATABASE_URL", test_url.render_as_string(hide_password=False)
            )
            monkeypatch.setenv("JWT_SECRET", TEST_SECRET)
            yield test_url
        finally:
            await engine.dispose()
            async with admin.connect() as connection:
                await connection.execute(text(f'DROP DATABASE "{name}"'))
    finally:
        await admin.dispose()


@pytest_asyncio.fixture
async def client(postgres: URL) -> AsyncIterator[AsyncClient]:
    async with (
        app.router.lifespan_context(app),
        AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as http,
    ):
        yield http
