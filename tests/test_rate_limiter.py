"""
Tests for rate limiter (rate_limiter.py).
"""

import asyncio
import time

import pytest

from douyin_downloader.rate_limiter import AdaptiveRateLimiter, TokenBucket


class TestTokenBucket:
    """TokenBucket algorithm tests."""

    def test_initial_tokens(self):
        bucket = TokenBucket(rate=1.0, burst=3)
        assert bucket._tokens == 3.0

    def test_initial_tokens_burst(self):
        bucket = TokenBucket(rate=0.5, burst=5)
        assert bucket._tokens == 5.0

    @pytest.mark.asyncio
    async def test_acquire_single_no_wait(self):
        """First acquire within burst should not wait."""
        bucket = TokenBucket(rate=1.0, burst=3)
        start = time.monotonic()
        await bucket.acquire()
        elapsed = time.monotonic() - start
        assert elapsed < 0.1  # Should be nearly instant
        assert bucket._tokens >= 1.5  # ~2 tokens remaining

    @pytest.mark.asyncio
    async def test_acquire_depletes_burst(self):
        """After burst is depleted, acquire should wait."""
        bucket = TokenBucket(rate=100.0, burst=1)  # Very fast refill
        await bucket.acquire()  # consumes the 1 token
        # Immediately try again — should need to wait briefly
        start = time.monotonic()
        await bucket.acquire()
        elapsed = time.monotonic() - start
        # With rate=100, wait should be ~0.01s
        assert elapsed < 0.1

    @pytest.mark.asyncio
    async def test_acquire_slow_rate(self):
        """With very slow rate, acquire should wait."""
        bucket = TokenBucket(rate=2.0, burst=1)  # 2 tokens/sec, burst=1
        await bucket.acquire()  # use the burst token
        start = time.monotonic()
        await bucket.acquire()  # need to wait ~0.5s for a new token
        elapsed = time.monotonic() - start
        assert 0.3 <= elapsed <= 1.0  # ~0.5s with some tolerance

    @pytest.mark.asyncio
    async def test_acquire_refills_over_time(self):
        """Tokens refill when we wait."""
        bucket = TokenBucket(rate=50.0, burst=5)  # 50 tokens/sec
        # Use all burst tokens
        for _ in range(5):
            await bucket.acquire()
        # Wait for refill
        await asyncio.sleep(0.1)  # should generate ~5 tokens
        start = time.monotonic()
        await bucket.acquire()  # should be instant now
        elapsed = time.monotonic() - start
        assert elapsed < 0.1

    @pytest.mark.asyncio
    async def test_context_manager(self):
        bucket = TokenBucket(rate=10.0, burst=3)
        async with bucket:
            pass  # acquires and releases
        assert bucket._tokens >= 1.5  # used 1 token from burst=3


class TestAdaptiveRateLimiter:
    """AdaptiveRateLimiter tests."""

    @pytest.mark.asyncio
    async def test_wait_includes_jitter(self):
        limiter = AdaptiveRateLimiter(
            rate=10.0, burst=5, min_delay=0.01, max_delay=0.05
        )
        start = time.monotonic()
        await limiter.wait()
        elapsed = time.monotonic() - start
        # Should include at least the min delay jitter
        assert elapsed >= 0.005  # small tolerance for timer precision

    @pytest.mark.asyncio
    async def test_multiple_waits(self):
        limiter = AdaptiveRateLimiter(
            rate=20.0, burst=3, min_delay=0.01, max_delay=0.03
        )
        start = time.monotonic()
        for _ in range(3):
            await limiter.wait()
        elapsed = time.monotonic() - start
        # 3 waits, each with some jitter
        assert elapsed >= 0.02
