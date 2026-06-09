"""
Token bucket rate limiter for controlling request frequency.
"""

import asyncio
import random
import time


class TokenBucket:
    """
    Token bucket algorithm for rate limiting.

    Example:
        limiter = TokenBucket(rate=0.5, burst=3)  # 1 request per 2 seconds
        async with limiter:
            ...  # rate-limited work
    """

    def __init__(self, rate: float, burst: int = 1):
        """
        Args:
            rate: Sustained operations per second (e.g. 0.5 = one per 2s).
            burst: Maximum burst size (immediate tokens available).
        """
        self._rate = rate
        self._burst = burst
        self._tokens = float(burst)
        self._last_refill = time.monotonic()
        self._lock = asyncio.Lock()

    def _refill(self):
        """Refill tokens based on elapsed time."""
        now = time.monotonic()
        elapsed = now - self._last_refill
        self._tokens = min(self._burst, self._tokens + elapsed * self._rate)
        self._last_refill = now

    async def acquire(self):
        """
        Wait until a token is available and consume it.

        This is the main method — call before each rate-limited operation.
        """
        async with self._lock:
            self._refill()
            if self._tokens >= 1.0:
                self._tokens -= 1.0
                return

            # Calculate how long to wait for a token
            wait_time = (1.0 - self._tokens) / self._rate
            self._tokens = 0.0  # will be consumed when we wake up

        # Sleep outside the lock so other coroutines can refill
        await asyncio.sleep(wait_time)

    async def __aenter__(self):
        await self.acquire()
        return self

    async def __aexit__(self, *args):
        pass


class AdaptiveRateLimiter:
    """
    Rate limiter with human-like random delays.

    Adds a random jitter on top of the token bucket to make
    request patterns look organic rather than mechanical.
    """

    def __init__(
        self,
        rate: float,
        burst: int = 1,
        min_delay: float = 1.0,
        max_delay: float = 3.0,
    ):
        self._bucket = TokenBucket(rate, burst)
        self._min_delay = min_delay
        self._max_delay = max_delay

    async def wait(self):
        """
        Wait for both token availability and a random human-like delay.
        """
        await self._bucket.acquire()
        # Add random jitter using beta distribution (skewed toward min_delay)
        jitter = self._min_delay + random.betavariate(2, 5) * (self._max_delay - self._min_delay)
        await asyncio.sleep(jitter)
