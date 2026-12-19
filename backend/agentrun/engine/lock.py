from __future__ import annotations

import uuid

_RENEW_LUA = """
if redis.call('GET', KEYS[1]) == ARGV[1] then
  return redis.call('EXPIRE', KEYS[1], ARGV[2])
end
return 0
"""

_RELEASE_LUA = """
if redis.call('GET', KEYS[1]) == ARGV[1] then
  return redis.call('DEL', KEYS[1])
end
return 0
"""


class RunLock:
    """Redis lease lock with safe renew/release; prevents duplicate run execution."""

    def __init__(self, redis, key: str, token: str, ttl_seconds: int = 300):
        self.redis = redis
        self.key = key
        self.token = token
        self.ttl_seconds = ttl_seconds

    @classmethod
    async def acquire(cls, redis, run_id: str, owner: str, ttl_seconds: int = 300) -> "RunLock | None":
        token = f"{owner}:{uuid.uuid4().hex}"
        key = f"agentrun:lock:run:{run_id}"
        ok = await redis.set(key, token, nx=True, ex=ttl_seconds)
        if not ok:
            return None
        return cls(redis, key, token, ttl_seconds)

    async def renew(self) -> bool:
        try:
            result = await self.redis.eval(_RENEW_LUA, 1, self.key, self.token, self.ttl_seconds)
            return bool(int(result or 0))
        except Exception:
            return False

    async def release(self) -> None:
        try:
            await self.redis.eval(_RELEASE_LUA, 1, self.key, self.token)
        except Exception:
            pass
