"""
Authentication API routes — register, login, me, logout.

Mounted at /api/auth/* in app.py.
"""

import logging
import time
from collections import defaultdict

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from douyin_downloader.auth import (
    create_user_token,
    generate_user_id,
    hash_password,
    is_valid_email,
    verify_password,
    verify_user_token,
)
from douyin_downloader.database import UserRecord
from douyin_downloader.database_async import AsyncVideoRepository

from web.middleware import COOKIE_KWARGS, COOKIE_NAME

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/auth", tags=["auth"])

# ── Rate limiter ──────────────────────────────────────────────────────────

_MAX_ATTEMPTS = 10       # max requests per window
_WINDOW_SECS = 300       # 5 minutes
_rate_limit: dict[str, list[float]] = defaultdict(list)


def _check_rate_limit(ip: str) -> bool:
    """Return True if rate limit exceeded for this IP."""
    now = time.time()
    cutoff = now - _WINDOW_SECS
    _rate_limit[ip] = [t for t in _rate_limit[ip] if t > cutoff]
    if len(_rate_limit[ip]) >= _MAX_ATTEMPTS:
        return True
    _rate_limit[ip].append(now)
    return False

# ── Cookie helper ─────────────────────────────────────────────────────────

def _make_auth_response(data: dict, token: str | None = None) -> JSONResponse:
    """Build a JSON response, optionally setting auth cookie."""
    resp = JSONResponse(data)
    if token:
        resp.set_cookie(COOKIE_NAME, token, **COOKIE_KWARGS)
    return resp

def _clear_cookie_response(data: dict) -> JSONResponse:
    """Build a JSON response that clears the auth cookie."""
    resp = JSONResponse(data)
    resp.delete_cookie(COOKIE_NAME, path="/")
    return resp


# ── Request models ─────────────────────────────────────────────────────────

class RegisterRequest(BaseModel):
    email: str = Field(..., min_length=5, max_length=255, description="Email address")
    password: str = Field(..., min_length=6, max_length=128, description="Password")

class LoginRequest(BaseModel):
    email: str = Field(..., description="Email address")
    password: str = Field(..., description="Password")


# ── Helpers ────────────────────────────────────────────────────────────────

async def _get_current_user_from_cookie(request: Request) -> UserRecord | None:
    """Extract and validate current user from cookie (without auto-creating)."""
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        return None
    payload = verify_user_token(token)
    if not payload:
        return None
    user_id = payload.get("sub")
    if not user_id:
        return None

    repo = AsyncVideoRepository()
    try:
        await repo._ensure_session()
        from sqlalchemy import select
        stmt = select(UserRecord).filter_by(user_id=user_id)
        result = await repo._session.execute(stmt)
        return result.scalar_one_or_none()
    except Exception as e:
        logger.error("DB lookup failed: %s", e)
        return None
    finally:
        await repo.close()


# ── Endpoints ──────────────────────────────────────────────────────────────

@router.get("/me")
async def me(request: Request):
    """Get current user info from cookie."""
    user = await _get_current_user_from_cookie(request)
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return {
        "user_id": user.user_id,
        "type": user.type,
        "email": user.email,
        "created_at": user.created_at.isoformat() if user.created_at else None,
    }


@router.post("/register")
async def register(req: RegisterRequest, request: Request):
    """
    Register an email+password account.

    - If the user already has an anonymous cookie, upgrades that account.
    - If no cookie, creates a new registered account.
    - If email already taken, returns 409.
    """
    ip = request.client.host if request.client else "unknown"
    if _check_rate_limit(ip):
        raise HTTPException(status_code=429, detail="请求过于频繁，请 5 分钟后再试")
    email = req.email.strip().lower()
    if not is_valid_email(email):
        raise HTTPException(status_code=400, detail="Invalid email format")

    repo = AsyncVideoRepository()
    try:
        await repo._ensure_session()
        from sqlalchemy import select

        # Check if email already registered
        stmt = select(UserRecord).filter_by(email=email)
        result = await repo._session.execute(stmt)
        if result.scalar_one_or_none():
            raise HTTPException(status_code=409, detail="Email already registered")

        # Get current anonymous user from cookie
        current_user = await _get_current_user_from_cookie(request)

        if current_user and current_user.type == "anonymous":
            # Upgrade existing anonymous account
            current_user.email = email
            current_user.password_hash = hash_password(req.password)
            current_user.type = "registered"
            await repo._session.commit()
            user_id = current_user.user_id
            logger.info("Upgraded anonymous user %s to registered (%s)", user_id, email)
        else:
            # Create new registered account
            user_id = generate_user_id()
            new_user = UserRecord(
                user_id=user_id,
                email=email,
                password_hash=hash_password(req.password),
                type="registered",
            )
            repo._session.add(new_user)
            await repo._session.commit()
            logger.info("Created registered user: %s (%s)", user_id, email)

        token = create_user_token(user_id, "registered")
        return _make_auth_response({
            "success": True,
            "user_id": user_id,
            "type": "registered",
            "email": email,
            "message": "注册成功！",
        }, token)

    except HTTPException:
        raise
    except Exception as e:
        logger.error("Registration failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="Registration failed")
    finally:
        await repo.close()


@router.post("/login")
async def login(req: LoginRequest, request: Request):
    """Login with email + password."""
    ip = request.client.host if request.client else "unknown"
    if _check_rate_limit(ip):
        raise HTTPException(status_code=429, detail="请求过于频繁，请 5 分钟后再试")
    email = req.email.strip().lower()

    repo = AsyncVideoRepository()
    try:
        await repo._ensure_session()
        from sqlalchemy import select

        stmt = select(UserRecord).filter_by(email=email, type="registered")
        result = await repo._session.execute(stmt)
        user = result.scalar_one_or_none()

        if not user or not verify_password(req.password, user.password_hash or ""):
            raise HTTPException(status_code=401, detail="邮箱或密码错误")

        token = create_user_token(user.user_id, user.type)
        return _make_auth_response({
            "success": True,
            "user_id": user.user_id,
            "type": user.type,
            "email": user.email,
            "message": "登录成功！",
        }, token)

    except HTTPException:
        raise
    except Exception as e:
        logger.error("Login failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="Login failed")
    finally:
        await repo.close()


@router.post("/logout")
async def logout():
    """Clear the auth cookie."""
    return _clear_cookie_response({"success": True, "message": "已退出登录"})
