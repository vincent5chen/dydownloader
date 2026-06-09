"""
Dependency injection helpers for FastAPI endpoints.

Usage:
    from web.deps import get_current_user

    @app.get("/api/example")
    async def example(user_id: str = Depends(get_current_user)):
        # user_id is guaranteed to be set by UserMiddleware
        ...
"""

from fastapi import Request


async def get_current_user(request: Request) -> str:
    """
    FastAPI dependency: returns the current user_id.

    Requires UserMiddleware to be installed (sets request.state.user_id).
    """
    return getattr(request.state, "user_id", "")


async def get_current_user_type(request: Request) -> str:
    """FastAPI dependency: returns the current user_type."""
    return getattr(request.state, "user_type", "anonymous")
