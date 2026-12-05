"""资源归还不仅要覆盖成功路径，还要覆盖启动失败、取消和退出异常。"""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import text

import app.main as main_mod
from app.core.redis_client import RedisManager, redis_manager
from app.database.session import mysql_engine, pg_engine

pytestmark = pytest.mark.integration


@pytest.mark.asyncio
@pytest.mark.parametrize("failure_at", [None, "startup", "running"])
async def test_lifespan_releases_resources_on_every_exit(monkeypatch, failure_at):
    startup = AsyncMock(
        side_effect=RuntimeError("startup failed") if failure_at == "startup" else None
    )
    close_redis = AsyncMock()
    close_mysql = AsyncMock()
    close_pg = AsyncMock()
    monkeypatch.setattr(main_mod, "_startup", startup)
    monkeypatch.setattr(redis_manager, "close", close_redis)
    monkeypatch.setattr("app.database.session.mysql_engine", SimpleNamespace(dispose=close_mysql))
    monkeypatch.setattr("app.database.session.pg_engine", SimpleNamespace(dispose=close_pg))

    async def run():
        async with main_mod.lifespan(main_mod.app):
            if failure_at == "running":
                raise RuntimeError("running failed")

    if failure_at:
        with pytest.raises(RuntimeError, match=f"{failure_at} failed"):
            await run()
    else:
        await run()

    for close in (close_redis, close_mysql, close_pg):
        close.assert_awaited_once()


@pytest.mark.asyncio
async def test_one_cleanup_failure_does_not_skip_other_resources(monkeypatch):
    close_mysql = AsyncMock()
    close_pg = AsyncMock()
    monkeypatch.setattr(main_mod, "_startup", AsyncMock())
    monkeypatch.setattr(redis_manager, "close", AsyncMock(side_effect=RuntimeError("close failed")))
    monkeypatch.setattr("app.database.session.mysql_engine", SimpleNamespace(dispose=close_mysql))
    monkeypatch.setattr("app.database.session.pg_engine", SimpleNamespace(dispose=close_pg))

    with pytest.raises(RuntimeError, match="close failed"):
        async with main_mod.lifespan(main_mod.app):
            pass

    close_mysql.assert_awaited_once()
    close_pg.assert_awaited_once()


@pytest.mark.asyncio
async def test_redis_close_is_idempotent_and_allows_reconnect(monkeypatch):
    client = AsyncMock()
    monkeypatch.setattr("redis.asyncio.from_url", lambda *args, **kwargs: client)
    manager = RedisManager()
    assert await manager.get_client() is client

    await manager.close()
    await manager.close()
    client.aclose.assert_awaited_once()
    assert not manager.is_available
    assert manager._client is None

    assert await manager.get_client() is client
    await manager.close()
    assert client.aclose.await_count == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("cancelled", [False, True])
async def test_failed_redis_ping_closes_partial_client(monkeypatch, cancelled):
    client = AsyncMock()
    client.ping.side_effect = asyncio.CancelledError() if cancelled else OSError("ping failed")
    monkeypatch.setattr("redis.asyncio.from_url", lambda *args, **kwargs: client)
    manager = RedisManager()

    if cancelled:
        with pytest.raises(asyncio.CancelledError):
            await manager.get_client()
    else:
        assert await manager.get_client() is None
        # 失败后仍有冷却，不能每个请求都重新连。
        assert await manager.get_client() is None
        client.ping.assert_awaited_once()

    client.aclose.assert_awaited_once()
    assert manager._client is None
    assert not manager.is_available


@pytest.mark.integration
@pytest.mark.asyncio
async def test_real_lifespan_closes_pooled_connections(db_available):
    if not db_available:
        pytest.skip("MySQL/PG 端口不可达，跳过集成测试")

    async with main_mod.lifespan(main_mod.app):
        for engine in (mysql_engine, pg_engine):
            async with engine.connect() as conn:
                assert await conn.scalar(text("SELECT 1")) == 1
            assert engine.pool.checkedin() > 0
        client = await redis_manager.get_client()
        assert client is not None, "此集成用例需要真实 Redis"
        assert await client.ping()

    assert mysql_engine.pool.checkedin() == 0
    assert pg_engine.pool.checkedin() == 0
    assert not redis_manager.is_available
    assert redis_manager._client is None
