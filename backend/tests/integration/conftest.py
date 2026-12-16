import asyncio
import os
import secrets
import sys
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import Settings
from app.main import create_app

ORIGIN = "http://localhost:8080"


@pytest.fixture
async def app():
    test_database = os.getenv("CORANTO_TEST_DATABASE_URL")
    test_redis = os.getenv("CORANTO_TEST_REDIS_URL")
    if not test_database or not test_redis:
        pytest.skip("需要 CORANTO_TEST_DATABASE_URL 和 CORANTO_TEST_REDIS_URL")

    # 每个测试用独立空数据库，不清理调用方连接串所指向的数据库。
    base_url = make_url(test_database)
    database = f"coranto_test_{uuid4().hex}"
    owner = create_async_engine(base_url, isolation_level="AUTOCOMMIT", hide_parameters=True)
    async with owner.connect() as connection:
        await connection.execute(text(f"CREATE DATABASE {database}"))

    try:
        url = base_url.set(database=database).render_as_string(hide_password=False)
        secret = secrets.token_urlsafe(32)
        settings = Settings(
            _env_file=None,
            database_url=url,
            redis_url=test_redis,
            coranto_secret_key=secret,
            coranto_allowed_origins=(
                f"{ORIGIN},https://coranto.example.com:443,https://coranto.example.com:5443"
            ),
            coranto_quota_timezone="",
            tz="",
        )
        process = await asyncio.create_subprocess_exec(
            sys.executable,
            "-m",
            "alembic",
            "upgrade",
            "head",
            env={
                **os.environ,
                "DATABASE_URL": url,
                "REDIS_URL": test_redis,
                "CORANTO_SECRET_KEY": secret,
            },
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await process.communicate()
        assert process.returncode == 0, (stdout + stderr).decode(errors="replace")
        application = create_app(settings)
        ready = asyncio.get_running_loop().create_future()
        shutdown = asyncio.Event()

        async def lifespan():
            # MCP SDK 的 AnyIO 任务组需要在同一任务内进入和退出。
            async with application.router.lifespan_context(application):
                ready.set_result(None)
                await shutdown.wait()

        lifetime = asyncio.create_task(lifespan())
        try:
            await asyncio.wait((ready, lifetime), return_when=asyncio.FIRST_COMPLETED)
            if lifetime.done():
                await lifetime
            yield application
        finally:
            shutdown.set()
            await lifetime
    finally:
        async with owner.connect() as connection:
            await connection.execute(text(f"DROP DATABASE {database}"))
        await owner.dispose()


@pytest.fixture
def new_client(app):
    def make(*, origin=ORIGIN):
        fake_ip = f"fixture-{uuid4().hex}"
        return AsyncClient(
            transport=ASGITransport(app=app, client=(fake_ip, 12345)),
            base_url=origin,
            headers={"Origin": origin},
        )

    return make
