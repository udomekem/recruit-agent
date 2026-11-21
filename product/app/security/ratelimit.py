"""Fixed window rate limits for the public routes (phase 9 brief Q1).

A limit is (key, how many, window seconds). Redis counts with INCR and EXPIRE, so every
API process shares the count. Tests use the in-memory limiter with a fixed clock. A
Redis outage lets requests through (the limit is a guard against abuse, not a gate for
real candidates) and is logged.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

log = logging.getLogger(__name__)


class RateLimited(Exception):
    def __init__(self, retry_after: int) -> None:
        super().__init__(f"too many requests; try again in {retry_after} seconds")
        self.retry_after = retry_after


class Limiter(Protocol):
    async def hit(self, key: str, limit: int, window: int) -> None: ...


def bucket(*parts: str) -> str:
    """A key that holds no personal data (IP addresses and tokens are hashed)."""
    return "rl:" + hashlib.sha256("|".join(parts).encode()).hexdigest()[:32]


@dataclass
class MemoryLimiter:
    clock: Callable[[], float] = time.time
    counts: dict[str, int] = field(default_factory=dict)

    async def hit(self, key: str, limit: int, window: int) -> None:
        if limit <= 0:
            return
        now = self.clock()
        slot = f"{key}:{int(now // window)}"
        self.counts[slot] = self.counts.get(slot, 0) + 1
        if self.counts[slot] > limit:
            raise RateLimited(int(window - now % window) + 1)


class RedisLimiter:
    def __init__(self, redis_url: str) -> None:
        self._url = redis_url
        self._r: Any = None

    async def hit(self, key: str, limit: int, window: int) -> None:
        if limit <= 0:
            return
        try:
            if self._r is None:
                from redis.asyncio import Redis

                self._r = Redis.from_url(self._url)
            now = time.time()
            slot = f"{key}:{int(now // window)}"
            n = await self._r.incr(slot)
            if n == 1:
                await self._r.expire(slot, window + 1)
        except Exception as exc:  # Redis down: let the request through, log it
            log.warning("rate limiter unavailable: %s", type(exc).__name__)
            return
        if n > limit:
            raise RateLimited(int(window - now % window) + 1)


async def guard(request: Any, settings: Any, *, scope: str, ident: str, per_hour: int) -> None:
    """Burst limit per client address, then the hourly limit for (scope, ident)."""
    if not settings.rate_limit_enabled:
        return
    # The recruiter's own tooling (the demo seed) carries the recruiter token: not limited.
    token = settings.recruiter_token.get_secret_value() if settings.recruiter_token else ""
    auth = request.headers.get("authorization", "")
    if token and hmac.compare_digest(auth, f"Bearer {token}"):
        return
    limiter: Limiter | None = getattr(request.app.state, "limiter", None)
    if limiter is None:
        return
    ip = request.client.host if request.client else "unknown"
    await limiter.hit(bucket("burst", scope, ip), settings.rate_burst_per_second, 1)
    await limiter.hit(bucket(scope, ident), per_hour, 3600)
