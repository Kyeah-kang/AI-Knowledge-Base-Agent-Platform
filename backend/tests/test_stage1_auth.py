import asyncio
from uuid import uuid4

import pytest

from app.core import token_store
from app.core.redis_client import redis_manager


@pytest.mark.integration
@pytest.mark.asyncio
async def test_refresh_consumption_is_atomic_under_twenty_contenders():
    client = await redis_manager.get_client()
    assert client is not None, "This acceptance test requires Redis"
    jti = f"stage1-{uuid4().hex}"
    await token_store.register_refresh(jti, 73, 60)
    try:
        results = await asyncio.gather(*(token_store.consume_refresh(jti) for _ in range(20)))
        assert results.count((True, 73)) == 1
        assert results.count((True, None)) == 19
    finally:
        await token_store.revoke_refresh(jti)


@pytest.mark.integration
@pytest.mark.asyncio
async def test_access_revocation_is_visible_in_redis_until_ttl_expires():
    client = await redis_manager.get_client()
    assert client is not None, "This acceptance test requires isolated Redis"
    jti = f"stage1-access-{uuid4().hex}"
    key = f"auth:access:revoked:{jti}"
    try:
        assert await token_store.revoke_access(jti, 60)
        assert await token_store.check_access(jti) == (True, True)
        ttl_ms = await client.pttl(key)
        assert 0 < ttl_ms <= 60_000
    finally:
        await client.delete(key)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_corrupt_refresh_value_is_invalid_not_an_outage(monkeypatch):
    class Redis:
        async def get_client(self):
            return self

        async def getdel(self, key):
            return "corrupt"

    monkeypatch.setattr(token_store, "redis_manager", Redis())
    assert await token_store.consume_refresh("invalid") == (True, None)
