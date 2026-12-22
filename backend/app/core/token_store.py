"""
Token 的服务端状态 —— Refresh Token 轮换与 Access Token 吊销。

解决两个问题：
  1. **refresh 不轮换**：一张 refresh token 泄露后可以长期复用。现在每次刷新都会
     消费掉旧的 jti 并签发新的（一次性使用），重放旧 token 直接 401。
  2. 登出会把当前 Access Token 的 jti 加入 Redis 撤销表，直到其自然过期。

Access Token 撤销检查在 Redis 不可用时 fail-closed；Refresh Token 轮换继续沿用
既有 fail-open 策略。
"""

import logging

from app.core import metrics
from app.core.redis_client import redis_manager

logger = logging.getLogger(__name__)

_KEY_PREFIX = "auth:refresh:"
_ACCESS_KEY_PREFIX = "auth:access:revoked:"


def _key(jti: str) -> str:
    return f"{_KEY_PREFIX}{jti}"


def _access_key(jti: str) -> str:
    return f"{_ACCESS_KEY_PREFIX}{jti}"


async def revoke_access(jti: str, ttl_seconds: float) -> bool:
    """记录 Access Token 吊销状态，直到该 token 自然过期。"""
    if not jti or ttl_seconds <= 0:
        return True
    client = await redis_manager.get_client()
    if client is None:
        metrics.incr("access_token_store_total", status="unavailable")
        return False
    try:
        # Millisecond precision avoids expiring the denylist entry before JWT exp.
        await client.set(_access_key(jti), "1", px=max(1, int(ttl_seconds * 1000)))
    except Exception:
        logger.warning("写入 access jti 吊销状态失败")
        metrics.incr("access_token_store_total", status="error")
        return False
    metrics.incr("access_token_store_total", status="revoked")
    return True


async def check_access(jti: str) -> tuple[bool, bool]:
    """返回 (存储可用, 是否已吊销)，存储不可用时由调用方拒绝请求。"""
    client = await redis_manager.get_client()
    if client is None:
        metrics.incr("access_token_store_total", status="unavailable")
        return False, False
    try:
        revoked = bool(await client.exists(_access_key(jti)))
    except Exception:
        logger.warning("检查 access jti 吊销状态失败")
        metrics.incr("access_token_store_total", status="error")
        return False, False
    metrics.incr("access_token_store_total", status="revoked" if revoked else "active")
    return True, revoked


async def register_refresh(jti: str, user_id: int, ttl_seconds: int) -> bool:
    """登录/刷新成功后登记新的 refresh jti"""
    ok = await redis_manager.set(_key(jti), str(user_id), expire=max(ttl_seconds, 60))
    if not ok:
        metrics.incr("refresh_token_store_total", status="unavailable")
    return ok


async def consume_refresh(jti: str) -> tuple[bool, int | None]:
    """
    消费一个 refresh jti（一次性）。

    返回：
        (store_available, user_id)
        - (False, None) → Redis 不可用，无法判定，调用方应放行
        - (True, None)  → token 不存在/已被用过/已被吊销 → 调用方应返回 401
        - (True, uid)   → 合法且已被消费
    """
    client = await redis_manager.get_client()
    if client is None:
        metrics.incr("refresh_token_store_total", status="unavailable")
        return False, None

    try:
        # Redis 7 GETDEL is one atomic operation; GET followed by DELETE is not.
        raw = await client.getdel(_key(jti))
    except Exception as e:
        logger.warning("消费 refresh jti 失败（放行）: %s", e)
        metrics.incr("refresh_token_store_total", status="error")
        return False, None

    try:
        user_id = int(raw) if raw is not None else 0
    except (TypeError, ValueError):
        user_id = 0
    if user_id <= 0:
        metrics.incr("refresh_token_store_total", status="invalid")
        return True, None
    metrics.incr("refresh_token_store_total", status="rotated")
    return True, user_id


async def revoke_refresh(jti: str) -> bool:
    """登出：吊销 refresh jti"""
    existed = await redis_manager.delete(_key(jti))
    metrics.incr("refresh_token_store_total", status="revoked" if existed else "revoke_miss")
    return existed
