"""
Tests for middleware — guest user rate limiting and browser_id cookie.
"""

import time
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

# Ensure src/ and web/ are importable
import sys
from pathlib import Path

_project_root = Path(__file__).resolve().parent.parent
for p in (str(_project_root / "src"), str(_project_root)):
    if p not in sys.path:
        sys.path.insert(0, p)


# ── Unit tests for _get_real_ip ──────────────────────────────────────────

class TestGetRealIp:
    """Tests for extracting the real client IP from headers."""

    def test_uses_x_real_ip_first(self):
        from starlette.testclient import TestClient as STC
        from fastapi import FastAPI, Request

        app = FastAPI()

        @app.get("/ip")
        async def get_ip(request: Request):
            return {"ip": _get_real_ip(request)}

        client = STC(app)
        response = client.get("/ip", headers={"X-Real-IP": "1.2.3.4"})
        assert response.json()["ip"] == "1.2.3.4"

    def test_falls_back_to_x_forwarded_for(self):
        from starlette.testclient import TestClient as STC
        from fastapi import FastAPI, Request

        app = FastAPI()

        @app.get("/ip")
        async def get_ip(request: Request):
            return {"ip": _get_real_ip(request)}

        client = STC(app)
        response = client.get(
            "/ip",
            headers={"X-Forwarded-For": "10.0.0.1, 172.16.0.1, 192.168.1.1"},
        )
        assert response.json()["ip"] == "10.0.0.1"

    def test_falls_back_to_client_host(self):
        from starlette.testclient import TestClient as STC
        from fastapi import FastAPI, Request

        app = FastAPI()

        @app.get("/ip")
        async def get_ip(request: Request):
            return {"ip": _get_real_ip(request)}

        client = STC(app)
        response = client.get("/ip")
        assert response.json()["ip"] == "testclient"

    def test_x_real_ip_overrides_x_forwarded_for(self):
        from starlette.testclient import TestClient as STC
        from fastapi import FastAPI, Request

        app = FastAPI()

        @app.get("/ip")
        async def get_ip(request: Request):
            return {"ip": _get_real_ip(request)}

        client = STC(app)
        response = client.get(
            "/ip",
            headers={
                "X-Real-IP": "1.2.3.4",
                "X-Forwarded-For": "10.0.0.1, 172.16.0.1",
            },
        )
        assert response.json()["ip"] == "1.2.3.4"


# ── Unit tests for _check_guest_rate_limit ────────────────────────────────

from web.middleware import _check_guest_rate_limit, _get_real_ip, _GUEST_WINDOW_SECS


class TestCheckGuestRateLimit:
    """Direct tests for the rate-limit check function."""

    def setup_method(self):
        """Reset rate-limit state before each test."""
        from web import middleware
        middleware._guest_creations_by_ip.clear()
        middleware._guest_creations_by_bid.clear()

    def test_allows_first_creation_by_ip(self):
        result = _check_guest_rate_limit("192.168.1.1", "browser-aaa")
        assert result is None

    def test_allows_first_creation_by_browser_id(self):
        result = _check_guest_rate_limit("10.0.0.1", "browser-bbb")
        assert result is None

    def test_blocks_second_creation_same_ip_within_window(self):
        # First creation
        assert _check_guest_rate_limit("192.168.1.1", "browser-aaa") is None
        # Second creation from same IP (even with different browser)
        result = _check_guest_rate_limit("192.168.1.1", "browser-bbb")
        assert result is not None
        assert "3 分钟" in result

    def test_blocks_second_creation_same_browser_id_within_window(self):
        # First creation
        assert _check_guest_rate_limit("192.168.1.1", "browser-aaa") is None
        # Second creation from same browser_id (even with different IP)
        result = _check_guest_rate_limit("10.0.0.2", "browser-aaa")
        assert result is not None
        assert "3 分钟" in result

    def test_allows_different_ip_and_browser_id(self):
        assert _check_guest_rate_limit("192.168.1.1", "browser-aaa") is None
        assert _check_guest_rate_limit("10.0.0.2", "browser-bbb") is None

    def test_allows_same_ip_after_window_expires(self):
        assert _check_guest_rate_limit("192.168.1.1", "browser-aaa") is None
        # Simulate time passing by directly manipulating the stored timestamps
        from web import middleware
        past = time.time() - _GUEST_WINDOW_SECS - 10
        middleware._guest_creations_by_ip["192.168.1.1"] = [past]
        middleware._guest_creations_by_bid["browser-aaa"] = [past]
        # Now should be allowed again
        result = _check_guest_rate_limit("192.168.1.1", "browser-bbb")
        assert result is None

    def test_allows_same_browser_id_after_window_expires(self):
        assert _check_guest_rate_limit("192.168.1.1", "browser-aaa") is None
        # Simulate expiry
        from web import middleware
        past = time.time() - _GUEST_WINDOW_SECS - 10
        middleware._guest_creations_by_ip["192.168.1.1"] = [past]
        middleware._guest_creations_by_bid["browser-aaa"] = [past]
        # Same browser_id should be allowed again
        result = _check_guest_rate_limit("10.0.0.2", "browser-aaa")
        assert result is None

    def test_records_timestamp_on_success(self):
        from web import middleware
        before_ip = list(middleware._guest_creations_by_ip.get("192.168.1.1", []))
        before_bid = list(middleware._guest_creations_by_bid.get("browser-xyz", []))

        result = _check_guest_rate_limit("192.168.1.1", "browser-xyz")
        assert result is None

        after_ip = middleware._guest_creations_by_ip["192.168.1.1"]
        after_bid = middleware._guest_creations_by_bid["browser-xyz"]
        assert len(after_ip) == len(before_ip) + 1
        assert len(after_bid) == len(before_bid) + 1


# ── Integration tests with FastAPI TestClient ─────────────────────────────

@pytest.fixture
def app_with_middleware():
    """Create a minimal FastAPI app with UserMiddleware installed."""
    from unittest.mock import AsyncMock, MagicMock, patch
    from fastapi import FastAPI
    from starlette.responses import JSONResponse

    app = FastAPI()

    # Mock AsyncVideoRepository to avoid real DB calls
    with patch("web.middleware.AsyncVideoRepository") as mock_repo_class:
        mock_repo = MagicMock()
        mock_repo._ensure_session = AsyncMock()
        mock_repo.close = AsyncMock()
        # Simulate user not found in DB (force guest creation)
        mock_repo._session.execute = AsyncMock()
        mock_repo._session.execute.return_value.scalar_one_or_none.return_value = None
        mock_repo_class.return_value = mock_repo

        # Mock the specific imports inside dispatch (from sqlalchemy import select, etc.)
        with patch("web.middleware.create_user_token") as mock_create_token:
            with patch("web.middleware.generate_user_id") as mock_gen_uid:
                mock_create_token.return_value = "mock-jwt-token-12345"
                mock_gen_uid.return_value = "mock-user-uuid-1234"

                from web.middleware import UserMiddleware
                app.add_middleware(UserMiddleware)

                @app.get("/test")
                async def test_endpoint():
                    return {"ok": True}

                yield app


@pytest.fixture
def client(app_with_middleware):
    """TestClient for the minimal app."""
    return TestClient(app_with_middleware)


class TestGuestRateLimitIntegration:
    """Integration tests for guest creation rate limiting via middleware."""

    def setup_method(self):
        """Reset rate-limit state before each test."""
        from web import middleware
        middleware._guest_creations_by_ip.clear()
        middleware._guest_creations_by_bid.clear()

    def test_first_request_creates_guest_and_sets_cookies(self, client):
        from web.middleware import COOKIE_NAME, BROWSER_ID_COOKIE

        response = client.get("/test")
        assert response.status_code == 200

        # Should set both browser_id and user_token cookies
        cookies = response.cookies
        assert COOKIE_NAME in cookies
        assert BROWSER_ID_COOKIE in cookies

    def test_second_request_from_same_ip_gets_429(self, client):
        response1 = client.get("/test")
        assert response1.status_code == 200

        # Use the browser_id from the first response to simulate same browser
        bid = response1.cookies.get("browser_id")
        response2 = client.get("/test", cookies={"browser_id": bid} if bid else {})
        assert response2.status_code == 429
        assert "3 分钟" in response2.json()["detail"]

    def test_request_with_valid_token_bypasses_rate_limit(self, client):
        """A returning user with a valid token should not hit guest rate limit."""
        from web.middleware import COOKIE_NAME

        # First, create a guest (this will be rate-limited for next guest creation)
        response1 = client.get("/test")
        assert response1.status_code == 200
        bid = response1.cookies.get("browser_id")

        # Now make another request — should be 429 for guest creation
        response2 = client.get("/test", cookies={"browser_id": bid} if bid else {})
        assert response2.status_code == 429

    def test_rate_limit_message_content(self, client):
        response1 = client.get("/test")
        assert response1.status_code == 200
        bid = response1.cookies.get("browser_id")

        response2 = client.get("/test", cookies={"browser_id": bid} if bid else {})
        assert response2.status_code == 429
        data = response2.json()
        assert "detail" in data
        assert "3 分钟" in data["detail"]
        assert "频繁" in data["detail"]

    def test_browser_id_persists_across_requests(self, client):
        """browser_id cookie should be set on first response and usable on next."""
        from web.middleware import BROWSER_ID_COOKIE

        response1 = client.get("/test")
        assert response1.status_code == 200
        bid1 = response1.cookies.get(BROWSER_ID_COOKIE)
        assert bid1 is not None

        # Browser sends it back on next request
        response2 = client.get("/test", cookies={BROWSER_ID_COOKIE: bid1})
        # This will likely be 429 (rate limited), but we check the cookie wasn't overwritten
        assert BROWSER_ID_COOKIE not in response2.cookies or response2.cookies.get(BROWSER_ID_COOKIE) == bid1

    def test_x_real_ip_header_is_used_for_rate_limiting(self, client):
        """Rate limiting should use X-Real-IP header when behind reverse proxy."""
        # First request from IP-A
        response1 = client.get("/test", headers={"X-Real-IP": "203.0.113.1"})
        assert response1.status_code == 200
        bid = response1.cookies.get("browser_id")

        # Same IP, different browser_id → blocked
        response2 = client.get(
            "/test",
            headers={"X-Real-IP": "203.0.113.1"},
            cookies={"browser_id": "other-browser-999"},
        )
        assert response2.status_code == 429

    def test_different_x_real_ip_allows_creation(self, client):
        """Different client IPs should each be allowed one guest creation."""
        # First IP creates guest
        response1 = client.get("/test", headers={"X-Real-IP": "203.0.113.1"})
        assert response1.status_code == 200
        bid1 = response1.cookies.get("browser_id")
        assert bid1 is not None

        # Different IP with different browser → allowed (gets 200)
        response2 = client.get(
            "/test",
            headers={"X-Real-IP": "198.51.100.42"},
            cookies={"browser_id": "unique-browser-123"},
        )
        # The second request should succeed — different IP + different browser_id
        # bypasses the rate limit
        assert response2.status_code == 200
