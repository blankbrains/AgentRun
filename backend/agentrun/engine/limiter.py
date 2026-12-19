from __future__ import annotations

import asyncio
import logging
import time
import uuid
from dataclasses import dataclass

from ..providers.errors import RateLimitExceeded

logger = logging.getLogger(__name__)

# Sliding-window Lua: tracks both request count (RPM) and token spend (TPM)
# in a single sorted set. Each member is "<tokens>:<uuid>" scored by epoch ms.
_ACQUIRE_LUA = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local rpm = tonumber(ARGV[3])
local tpm = tonumber(ARGV[4])
local cost = tonumber(ARGV[5])
local member = ARGV[6]

redis.call('ZREMRANGEBYSCORE', key, 0, now - window)
local entries = redis.call('ZRANGE', key, 0, -1)
local count = #entries
local sum = 0
for i = 1, count do
  local c = string.match(entries[i], '^(%-?%d+)')
  if c then sum = sum + tonumber(c) end
end
local rpm_exceeded = (rpm > 0) and (count + 1 > rpm)
local tpm_exceeded = (tpm > 0) and (sum + cost > tpm)
if rpm_exceeded or tpm_exceeded then
  local retry = window
  local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
  if oldest[2] then
    retry = math.max(0, tonumber(oldest[2]) + window - now)
  end
  return {0, count, sum, retry}
end
redis.call('ZADD', key, now, tostring(cost) .. ':' .. member)
redis.call('PEXPIRE', key, window + 5000)
return {1, count + 1, sum + cost, 0}
"""

_ADJUST_LUA = """
local key = KEYS[1]
local old_member = ARGV[1]
local new_member = ARGV[2]
local score = tonumber(ARGV[3])
local window = tonumber(ARGV[4])
if redis.call('ZSCORE', key, old_member) then
  redis.call('ZREM', key, old_member)
  redis.call('ZADD', key, score, new_member)
  redis.call('PEXPIRE', key, window + 5000)
  return 1
end
return 0
"""


@dataclass
class AcquireHandle:
    key: str
    request_id: str
    old_member: str
    score_ms: float
    reserved_tokens: int
    window_ms: int
    provider: str
    model: str


class RateLimiter:
    """Redis + Lua sliding-window limiter for RPM and token budget."""

    def __init__(self, redis_client, default_window_seconds: int = 60):
        self.redis = redis_client
        self.default_window_seconds = default_window_seconds

    @staticmethod
    def key_for(provider: str, model: str) -> str:
        return f"agentrun:rl:{provider}:{model}"

    async def acquire(
        self,
        *,
        provider: str,
        model: str,
        estimated_tokens: int,
        rpm: int = 0,
        tpm: int = 0,
        window_seconds: int = 60,
        max_wait_seconds: float = 30.0,
        now_ms: float | None = None,
    ) -> AcquireHandle | None:
        if rpm <= 0 and tpm <= 0:
            return None
        key = self.key_for(provider, model)
        request_id = uuid.uuid4().hex
        cost = max(0, int(estimated_tokens))
        window_ms = max(1000, int(window_seconds * 1000))
        deadline = time.monotonic() + max(0.0, max_wait_seconds)
        while True:
            now = now_ms if now_ms is not None else time.time() * 1000
            result = await self.redis.eval(
                _ACQUIRE_LUA, 1, key, now, window_ms, int(rpm), int(tpm), cost, request_id
            )
            allowed = int(result[0]) == 1
            if allowed:
                return AcquireHandle(
                    key=key,
                    request_id=request_id,
                    old_member=f"{cost}:{request_id}",
                    score_ms=float(now),
                    reserved_tokens=cost,
                    window_ms=window_ms,
                    provider=provider,
                    model=model,
                )
            retry_ms = int(result[3]) if len(result) > 3 else 200
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise RateLimitExceeded(
                    f"rate limit wait exceeded for {provider}/{model} "
                    f"(window count={result[1]}, tokens={result[2]}, rpm={rpm}, tpm={tpm})",
                    retry_after=max(0.0, retry_ms / 1000.0),
                )
            delay = min(max(0.05, retry_ms / 1000.0 + 0.02), remaining, 2.0)
            await asyncio.sleep(delay)

    async def adjust(self, handle: AcquireHandle | None, actual_tokens: int) -> None:
        if handle is None:
            return
        actual = max(0, int(actual_tokens))
        if actual == handle.reserved_tokens:
            return
        new_member = f"{actual}:{handle.request_id}"
        try:
            await self.redis.eval(
                _ADJUST_LUA,
                1,
                handle.key,
                handle.old_member,
                new_member,
                handle.score_ms,
                handle.window_ms,
            )
        except Exception as exc:  # pragma: no cover - limiter adjustment is best effort
            logger.warning("failed to adjust rate limit reservation: %s", exc)
