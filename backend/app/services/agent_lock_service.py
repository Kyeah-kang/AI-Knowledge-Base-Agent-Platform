import math

from app.core.config import settings
from app.core.redis_client import redis_manager


class AgentSessionBusy(Exception):
    pass


class AgentSessionUnavailable(AgentSessionBusy):
    pass


class AgentSessionLock:
    def __init__(self, tenant_id: int | None, session_id: int, ttl: int | None = None):
        self.key = f"agent:session-lock:{tenant_id or 0}:{session_id}"
        self.ttl = ttl if ttl is not None else math.ceil(settings.AGENT_MAX_TOTAL_SECONDS) + 60
        self.token: str | None = None

    async def acquire(self) -> None:
        if not redis_manager.is_available and await redis_manager.get_client() is None:
            raise AgentSessionUnavailable("Agent session lock unavailable")
        try:
            self.token = await redis_manager.acquire_lock(self.key, self.ttl)
        except ConnectionError as exc:
            raise AgentSessionUnavailable("Agent session lock unavailable") from exc
        if not self.token:
            raise AgentSessionBusy("Agent session is already running")

    async def release(self) -> None:
        if self.token:
            await redis_manager.release_lock(self.key, self.token)
            self.token = None
