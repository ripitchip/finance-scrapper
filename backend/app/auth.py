from __future__ import annotations

from typing import Annotated, Any

from fastapi import Depends, HTTPException, Request, status
from pydantic import BaseModel, Field


class AuthenticatedUser(BaseModel):
    sub: str
    email: str | None = None
    name: str | None = None
    groups: list[str] = Field(default_factory=list)
    permissions: set[str] = Field(default_factory=set)


def permissions_for_groups(
    groups: list[str],
    group_permissions: dict[str, frozenset[str]],
) -> set[str]:
    return {
        permission
        for group in groups
        for permission in group_permissions.get(group, frozenset())
    }


def user_from_claims(
    claims: dict[str, Any],
    group_permissions: dict[str, frozenset[str]],
) -> AuthenticatedUser:
    groups = [str(group) for group in claims.get("groups", [])]
    return AuthenticatedUser(
        sub=str(claims["sub"]),
        email=claims.get("email"),
        name=claims.get("name") or claims.get("preferred_username"),
        groups=groups,
        permissions=permissions_for_groups(groups, group_permissions),
    )


async def get_current_user(request: Request) -> AuthenticatedUser:
    user = request.session.get("user")
    if not request.app.state.settings.auth_required:
        return AuthenticatedUser(
            sub="local-dev",
            name="Local developer",
            groups=["/local-admin"],
            permissions={"imports:read", "imports:write", "imports:download"},
        )
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")
    return AuthenticatedUser.model_validate(user)


CurrentUser = Annotated[AuthenticatedUser, Depends(get_current_user)]


def require_permission(permission: str):
    async def dependency(user: CurrentUser) -> AuthenticatedUser:
        if permission not in user.permissions:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Missing permission: {permission}",
            )
        return user

    return dependency
