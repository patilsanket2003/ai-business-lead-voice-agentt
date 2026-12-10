"""Authentication & authorization dependencies for FastAPI routes.

Every protected /api route:
1. Validates the backend's own signed httpOnly session cookie (`zodiac_session`).
2. Checks `app_users` for matching `id` with `active = true`.
3. Optionally enforces `role == 'admin'` for admin-only endpoints.
"""

from dataclasses import dataclass
from fastapi import Depends, HTTPException, Request, status

from app.services.login_otp import SESSION_COOKIE_NAME, verify_session_token
from app.supabase_client import SupabaseClient, SupabaseError


@dataclass
class AuthenticatedUser:
    """Verified application user loaded from backend session cookie + app_users."""

    id: str
    email: str
    full_name: str
    role: str
    active: bool


def get_supabase(request: Request) -> SupabaseClient:
    """Retrieve shared SupabaseClient from FastAPI app state."""
    return request.app.state.supabase


async def get_current_user(
    request: Request,
    sb: SupabaseClient = Depends(get_supabase),
) -> AuthenticatedUser:
    """Verify backend httpOnly session cookie and confirm active row in app_users."""
    token = request.cookies.get(SESSION_COOKIE_NAME)
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )

    session_data = verify_session_token(request.app.state.settings.app_secret, token)
    if not session_data:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired session",
        )

    user_id = session_data["user_id"]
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
        email=session_data.get("email", ""),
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
