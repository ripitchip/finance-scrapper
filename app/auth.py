from __future__ import annotations

from functools import wraps
from typing import Callable

from fastapi import Request
from fastapi.responses import RedirectResponse


def is_authenticated(request: Request) -> bool:
    return bool(request.session.get("user"))


def require_user(auth_required: bool) -> Callable:
    def decorator(handler: Callable) -> Callable:
        @wraps(handler)
        async def wrapper(request: Request, *args, **kwargs):
            if auth_required and not is_authenticated(request):
                return RedirectResponse("/login", status_code=303)
            return await handler(request, *args, **kwargs)

        return wrapper

    return decorator
