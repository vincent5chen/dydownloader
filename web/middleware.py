"""
FastAPI middleware — injects user identity into every request.

On each request:
1. Reads user_token from cookies
2. No token → creates anonymous user → sets JWT cookie on response
3. Has token → verifies JWT → looks up user → injects request.state.user_id

After this middleware, all downstream handlers can rely on request.state.user_id.

Rate limiting for guest user creation:
- Same IP or same browser_id can only create 1 guest user per 3 minutes.
- browser_id is a persistent cookie separate from user_token, acting as a
  browser fingerprint that survives cookie clears.
"""

import logging
import time
import uuid
from collections import defaultdict

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from douyin_downloader.auth import (
    create_user_token,
    generate_user_id,
    verify_user_token,
)
from douyin_downloader.database_async import AsyncVideoRepository

logger = logging.getLogger(__name__)

# ── Cookie config ─────────────────────────────────────────────────────────

COOKIE_NAME = "user_token"
COOKIE_MAX_AGE = 365 * 24 * 60 * 60  # 1 year in seconds
COOKIE_KWARGS = {
    "httponly": True,
    "secure": False,       # Set True in production with HTTPS
    "samesite": "lax",
    "max_age": COOKIE_MAX_AGE,
    "path": "/",
}

BROWSER_ID_COOKIE = "browser_id"
BROWSER_ID_MAX_AGE = 365 * 24 * 60 * 60  # 1 year — long-lived fingerprint

# ── Guest creation rate limiter ───────────────────────────────────────────

_GUEST_WINDOW_SECS = 180  # 3 minutes
_GUEST_MAX_CREATES = 1     # max 1 guest user creation per window

# Track last guest-creation timestamps by key
_guest_creations_by_ip: dict[str, list[float]] = defaultdict(list)
_guest_creations_by_bid: dict[str, list[float]] = defaultdict(list)


def _get_real_ip(request: Request) -> str:
    """
    Extract the real client IP from reverse-proxy headers.

    Nginx sets X-Real-IP and X-Forwarded-For. If behind multiple proxies,
    X-Forwarded-For contains a comma-separated chain; the leftmost is the
    original client.
    """
    # X-Real-IP is a single IP set by nginx (most reliable when configured)
    real_ip = request.headers.get("X-Real-IP")
    if real_ip:
        return real_ip.strip()

    # X-Forwarded-For: take the leftmost (original client) IP
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",")[0].strip()

    # Fallback: direct connection IP
    return request.client.host if request.client else "unknown"


def _check_guest_rate_limit(ip: str, browser_id: str) -> str | None:
    """
    Check whether guest creation is rate-limited.

    Returns an error message string if rate-limited, or None if allowed.
    Records the attempt on success.
    """
    now = time.time()
    cutoff = now - _GUEST_WINDOW_SECS

    # Check IP
    _guest_creations_by_ip[ip] = [
        t for t in _guest_creations_by_ip[ip] if t > cutoff
    ]
    if len(_guest_creations_by_ip[ip]) >= _GUEST_MAX_CREATES:
        return "请求过于频繁，请 3 分钟后再试"

    # Check browser_id
    if browser_id:
        _guest_creations_by_bid[browser_id] = [
            t for t in _guest_creations_by_bid[browser_id] if t > cutoff
        ]
        if len(_guest_creations_by_bid[browser_id]) >= _GUEST_MAX_CREATES:
            return "请求过于频繁，请 3 分钟后再试"

    # Allowed — record the attempt
    _guest_creations_by_ip[ip].append(now)
    if browser_id:
        _guest_creations_by_bid[browser_id].append(now)

    return None


class UserMiddleware(BaseHTTPMiddleware):
    """
    Ensure every request has a valid user identity.

    - Anonymous visitors get a new user_id + JWT cookie automatically.
    - Returning visitors are recognized via their JWT cookie.
    - Guest creation is rate-limited: 1 per 3 min per IP + per browser_id.
    - request.state.user_id is always set after this middleware.
    """

    async def dispatch(self, request: Request, call_next):
        token = request.cookies.get(COOKIE_NAME)
        browser_id = request.cookies.get(BROWSER_ID_COOKIE) or ""
        user_id: str | None = None
        user_type: str = "anonymous"
        set_cookie: str | None = None
        set_browser_id: str | None = None

        # Ensure every visitor has a browser_id cookie for rate-limiting
        if not browser_id:
            browser_id = str(uuid.uuid4())
            set_browser_id = browser_id

        if token:
            payload = verify_user_token(token)
            if payload:
                user_id = payload.get("sub")
                user_type = payload.get("typ", "anonymous")

                # Verify user still exists in DB
                if user_id:
                    repo = AsyncVideoRepository()
                    try:
                        await repo._ensure_session()
                        from sqlalchemy import select
                        from douyin_downloader.database import UserRecord
                        stmt = select(UserRecord).filter_by(user_id=user_id)
                        result = await repo._session.execute(stmt)
                        if not result.scalar_one_or_none():
                            logger.warning(
                                "User %s from token not found in DB", user_id
                            )
                            user_id = None
                    except Exception as e:
                        logger.error("DB lookup failed in middleware: %s", e)
                        user_id = None
                    finally:
                        await repo.close()

        # ── No valid user → create anonymous account (with rate limit) ─
        if not user_id:
            ip = _get_real_ip(request)
            rate_limit_error = _check_guest_rate_limit(ip, browser_id)
            if rate_limit_error:
                # Return 429 without creating a guest user
                from fastapi.responses import JSONResponse
                resp = JSONResponse(
                    status_code=429,
                    content={"detail": rate_limit_error},
                )
                if set_browser_id:
                    resp.set_cookie(
                        BROWSER_ID_COOKIE, set_browser_id,
                        httponly=True, samesite="lax",
                        max_age=BROWSER_ID_MAX_AGE, path="/",
                    )
                return resp

            user_id = generate_user_id()
            user_type = "anonymous"
            token = create_user_token(user_id, user_type)

            # Persist to database
            repo = AsyncVideoRepository()
            try:
                await repo._ensure_session()
                from douyin_downloader.database import UserRecord
                new_user = UserRecord(
                    user_id=user_id,
                    type="anonymous",
                )
                repo._session.add(new_user)
                await repo._session.commit()
                logger.info("Created anonymous user: %s", user_id)
            except Exception as e:
                logger.error("Failed to create anonymous user: %s", e)
            finally:
                await repo.close()

            set_cookie = token

        # ── Inject into request state ──────────────────────────────────
        request.state.user_id = user_id
        request.state.user_type = user_type

        # ── Call through ───────────────────────────────────────────────
        response: Response = await call_next(request)

        # ── Set cookies ────────────────────────────────────────────────
        if set_browser_id:
            response.set_cookie(
                BROWSER_ID_COOKIE, set_browser_id,
                httponly=True, samesite="lax",
                max_age=BROWSER_ID_MAX_AGE, path="/",
            )
        if set_cookie:
            response.set_cookie(COOKIE_NAME, set_cookie, **COOKIE_KWARGS)
        elif token:
            # Refresh cookie max_age on each request
            response.set_cookie(COOKIE_NAME, token, **COOKIE_KWARGS)

        return response
