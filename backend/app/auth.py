"""Authentication & authorization dependencies for FastAPI routes.

Every protected /api route:
1. Validates the Bearer JWT against Supabase Auth.
2. Checks `app_users` for matching `id` with `active = true`.
3. Optionally enforces `role == 'admin'` for admin-only endpoints.
"""

from dataclasses import dataclass
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.supabase_client import SupabaseClient, SupabaseError

bearer_scheme = HTTPBearer(auto_error=False)


@dataclass
class AuthenticatedUser:
    """Verified application user loaded from Supabase Auth + app_users."""

    id: str
    email: str
    full_name: str
    role: str
    active: bool


def get_supabase(request: Request) -> SupabaseClient:
    """Retrieve shared SupabaseClient from FastAPI app state."""
    return request.app.state.supabase


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    sb: SupabaseClient = Depends(get_supabase),
) -> AuthenticatedUser:
    """Verify Supabase JWT and confirm user exists in app_users with active = true."""
    if not credentials or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing bearer token",
        )

    token = credentials.credentials
    try:
        auth_user = await sb.get_user_from_jwt(token)
    except SupabaseError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired session token",
        ) from exc

    user_id = auth_user.get("id")
    if not user_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token payload")

    try:
        rows = await sb.select(
            "app_users",
            columns="id,full_name,role,active",
            filters={"id": f"eq.{user_id}"},
            limit=1,
        )
    except SupabaseError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Database error checking user profile: {exc}",
        ) from exc

    if not rows:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User is not provisioned in app_users",
        )

    profile = rows[0]
    if not profile.get("active", False):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is deactivated",
        )

    return AuthenticatedUser(
        id=user_id,
        email=auth_user.get("email", ""),
        full_name=profile.get("full_name", ""),
        role=profile.get("role", "employee"),
        active=bool(profile.get("active", False)),
    )


async def require_admin(
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> AuthenticatedUser:
    """Restrict access to users with role == 'admin'."""
    if current_user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin privileges required",
        )
    return current_user

