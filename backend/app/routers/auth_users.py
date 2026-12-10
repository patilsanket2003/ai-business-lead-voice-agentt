"""Two-step authentication (Supabase password + emailed 6-digit OTP) & admin user management."""

from datetime import datetime, timedelta, timezone
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, EmailStr, Field

from app.auth import AuthenticatedUser, get_current_user, get_supabase, require_admin
from app.services.login_otp import (
    OTP_EXPIRY_MINUTES,
    OTP_MAX_ATTEMPTS,
    OTP_RESEND_COOLDOWN_SECONDS,
    SESSION_COOKIE_NAME,
    SESSION_TTL_SECONDS,
    cleanup_old_login_codes,
    generate_six_digit_code,
    hash_login_code,
    ip_login_limiter,
    ip_verify_limiter,
    issue_challenge_token,
    issue_session_token,
    user_login_limiter,
    user_verify_limiter,
    verify_challenge_token,
    verify_login_code_hash,
)
from app.services.mailer import send_email_with_retry
from app.supabase_client import SupabaseClient, SupabaseError

router = APIRouter(prefix="/api", tags=["auth-users"])


class LoginStep1Request(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class ResendCodeRequest(BaseModel):
    challenge_token: str = Field(min_length=10)


class VerifyCodeRequest(BaseModel):
    challenge_token: str = Field(min_length=10)
    code: str = Field(pattern=r"^\d{6}$")


class CreateUserRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str = Field(min_length=1, max_length=120)
    role: Literal["admin", "employee"] = "employee"


class UpdateUserRequest(BaseModel):
    active: bool | None = None
    role: Literal["admin", "employee"] | None = None
    full_name: str | None = Field(default=None, min_length=1, max_length=120)


def _client_ip(request: Request) -> str:
    real_ip = request.headers.get("X-Real-IP")
    if real_ip:
        return real_ip.strip()
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _mask_email(email: str) -> str:
    if "@" not in email:
        return email
    local, domain = email.split("@", 1)
    if len(local) <= 2:
        return f"{local[0]}***@{domain}"
    return f"{local[:2]}***{local[-1]}@{domain}"


def _parse_iso(ts: str) -> datetime:
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


async def _ensure_active_user(sb: SupabaseClient, user_id: str) -> dict:
    rows = await sb.select(
        "app_users",
        columns="id,full_name,role,active",
        filters={"id": f"eq.{user_id}"},
        limit=1,
    )
    if not rows or not rows[0].get("active", False):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is inactive or not provisioned in app_users",
        )
    return rows[0]


async def _issue_and_email_otp(
    request: Request,
    sb: SupabaseClient,
    user_id: str,
    email: str,
    client_ip: str,
) -> int:
    """Cleanup expired codes, enforce 60s resend cooldown, hash & store OTP, and email it."""
    await cleanup_old_login_codes(sb)

    now = datetime.now(timezone.utc)
    recent = await sb.select(
        "login_codes",
        columns="id,created_at,used_at",
        filters={"user_id": f"eq.{user_id}"},
        order="created_at.desc",
        limit=1,
    )
    if recent and recent[0].get("created_at"):
        elapsed = (now - _parse_iso(recent[0]["created_at"])).total_seconds()
        if elapsed < OTP_RESEND_COOLDOWN_SECONDS:
            wait_s = max(1, int(OTP_RESEND_COOLDOWN_SECONDS - elapsed))
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Please wait {wait_s} seconds before requesting another code.",
            )

    # Cancel any earlier unused codes for this user so only the newest code works
    await sb.update(
        "login_codes",
        {"user_id": f"eq.{user_id}", "used_at": "is.null"},
        {"used_at": now.isoformat()},
    )

    code = generate_six_digit_code()
    settings = request.app.state.settings
    code_hash = hash_login_code(settings.app_secret, user_id, code)
    expires_at = (now + timedelta(minutes=OTP_EXPIRY_MINUTES)).isoformat()

    created = await sb.insert(
        "login_codes",
        {
            "user_id": user_id,
            "code_hash": code_hash,
            "expires_at": expires_at,
            "attempts": 0,
            "ip": client_ip,
        },
    )
    row_id = created[0]["id"] if created else None

    ok, _, err = await send_email_with_retry(
        settings,
        email,
        "Your Zodiac BDE Caller verification code",
        (
            f"Your 6-digit login verification code is: {code}\n\n"
            f"It expires in {OTP_EXPIRY_MINUTES} minutes and can only be used once.\n"
            "If you did not try to sign in, ignore this email."
        ),
    )
    if not ok:
        if row_id:
            await sb.update("login_codes", {"id": f"eq.{row_id}"}, {"used_at": now.isoformat()})
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Could not email verification code: {err}",
        )

    return OTP_RESEND_COOLDOWN_SECONDS


@router.post("/auth/login-step1")
async def login_step1(
    body: LoginStep1Request,
    request: Request,
    sb: SupabaseClient = Depends(get_supabase),
):
    """Step 1: Verify email + password via Supabase Auth, check active app_users, email 6-digit OTP."""
    client_ip = _client_ip(request)
    email = body.email.strip().lower()

    if not ip_login_limiter.allow(f"ip:{client_ip}") or not user_login_limiter.allow(f"email:{email}"):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many login attempts. Please wait a few minutes and try again.",
        )

    try:
        auth_resp = await sb.sign_in_with_password(email, body.password)
    except SupabaseError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid login credentials",
        ) from exc

    auth_user = auth_resp.get("user") or {}
    user_id = auth_user.get("id")
    verified_email = (auth_user.get("email") or email).strip()
    if not user_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid login credentials")

    if not user_login_limiter.allow(f"uid:{user_id}"):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many login attempts for this user. Please wait and try again.",
        )

    await _ensure_active_user(sb, user_id)
    cooldown = await _issue_and_email_otp(request, sb, user_id, verified_email, client_ip)

    challenge_token = issue_challenge_token(request.app.state.settings.app_secret, user_id, verified_email)
    return {
        "step": "verify_code",
        "challenge_token": challenge_token,
        "masked_email": _mask_email(verified_email),
        "expires_in_seconds": OTP_EXPIRY_MINUTES * 60,
        "resend_after_seconds": cooldown,
    }


@router.post("/auth/resend-code")
async def resend_login_code(
    body: ResendCodeRequest,
    request: Request,
    sb: SupabaseClient = Depends(get_supabase),
):
    """Resend a fresh 6-digit login code after the 60-second cooldown."""
    client_ip = _client_ip(request)
    settings = request.app.state.settings
    challenge = verify_challenge_token(settings.app_secret, body.challenge_token)
    if not challenge:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Login challenge expired. Please enter your email and password again.",
        )

    user_id = challenge["user_id"]
    email = challenge["email"]

    if not ip_login_limiter.allow(f"ip:{client_ip}") or not user_login_limiter.allow(f"uid:{user_id}"):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many code requests. Please wait a few minutes.",
        )

    await _ensure_active_user(sb, user_id)
    cooldown = await _issue_and_email_otp(request, sb, user_id, email, client_ip)
    next_challenge = issue_challenge_token(settings.app_secret, user_id, email)
    return {
        "ok": True,
        "challenge_token": next_challenge,
        "resend_after_seconds": cooldown,
    }


@router.post("/auth/verify-code")
async def verify_login_code(
    body: VerifyCodeRequest,
    request: Request,
    response: Response,
    sb: SupabaseClient = Depends(get_supabase),
):
    """Step 2: Verify 6-digit OTP in constant time and issue 12h httpOnly session cookie."""
    client_ip = _client_ip(request)
    settings = request.app.state.settings
    challenge = verify_challenge_token(settings.app_secret, body.challenge_token)
    if not challenge:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Login challenge expired. Please sign in again.",
        )

    user_id = challenge["user_id"]
    email = challenge["email"]

    if not ip_verify_limiter.allow(f"ip:{client_ip}") or not user_verify_limiter.allow(f"uid:{user_id}"):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many verification attempts. Please wait and try again.",
        )

    await cleanup_old_login_codes(sb)
    profile = await _ensure_active_user(sb, user_id)

    rows = await sb.select(
        "login_codes",
        columns="id,code_hash,expires_at,attempts,used_at",
        filters={"user_id": f"eq.{user_id}", "used_at": "is.null"},
        order="created_at.desc",
        limit=1,
    )
    if not rows:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="No active verification code found. Please sign in again.",
        )

    record = rows[0]
    now = datetime.now(timezone.utc)

    if _parse_iso(record["expires_at"]) <= now:
        await sb.update("login_codes", {"id": f"eq.{record['id']}"}, {"used_at": now.isoformat()})
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Verification code expired. Please sign in again.",
        )

    attempts = int(record.get("attempts") or 0)
    if attempts >= OTP_MAX_ATTEMPTS:
        await sb.update("login_codes", {"id": f"eq.{record['id']}"}, {"used_at": now.isoformat()})
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Verification code cancelled after too many wrong attempts.",
        )

    if not verify_login_code_hash(settings.app_secret, user_id, body.code, record["code_hash"]):
        new_attempts = attempts + 1
        patch: dict = {"attempts": new_attempts}
        if new_attempts >= OTP_MAX_ATTEMPTS:
            patch["used_at"] = now.isoformat()
        await sb.update("login_codes", {"id": f"eq.{record['id']}"}, patch)
        if new_attempts >= OTP_MAX_ATTEMPTS:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Code cancelled after 5 wrong attempts. Please sign in again.",
            )
        remaining = OTP_MAX_ATTEMPTS - new_attempts
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid verification code ({remaining} attempts remaining).",
        )

    # Mark code single-use atomically (only if still unused)
    consumed = await sb.update(
        "login_codes",
        {"id": f"eq.{record['id']}", "used_at": "is.null"},
        {"used_at": now.isoformat()},
    )
    if not consumed:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Verification code has already been used.",
        )

    session_jwt = issue_session_token(settings.app_secret, user_id, email)
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=session_jwt,
        max_age=SESSION_TTL_SECONDS,
        httponly=True,
        secure=True,
        samesite="strict",
        path="/",
    )

    return {
        "authenticated": True,
        "user": {
            "id": user_id,
            "email": email,
            "full_name": profile.get("full_name", ""),
            "role": profile.get("role", "employee"),
            "active": bool(profile.get("active", False)),
        },
    }


@router.post("/auth/logout")
async def logout(response: Response):
    """Clear the backend session cookie."""
    response.delete_cookie(
        key=SESSION_COOKIE_NAME,
        httponly=True,
        secure=True,
        samesite="strict",
        path="/",
    )
    return {"logged_out": True}


@router.get("/me")
async def get_me(current_user: AuthenticatedUser = Depends(get_current_user)):
    """Return the authenticated active user's profile."""
    return {
        "id": current_user.id,
        "email": current_user.email,
        "full_name": current_user.full_name,
        "role": current_user.role,
        "active": current_user.active,
    }


@router.get("/users")
async def list_users(
    _: AuthenticatedUser = Depends(require_admin),
    sb: SupabaseClient = Depends(get_supabase),
):
    """Admin-only: list all users from app_users enriched with Auth email."""
    profiles = await sb.select("app_users", order="created_at.desc")
    try:
        auth_users = await sb.admin_list_users()
        email_map = {u["id"]: u.get("email", "") for u in auth_users}
    except SupabaseError:
        email_map = {}

    return {
        "users": [
            {
                **p,
                "email": email_map.get(p["id"], ""),
            }
            for p in profiles
        ]
    }


@router.post("/users", status_code=status.HTTP_201_CREATED)
async def create_user(
    body: CreateUserRequest,
    _: AuthenticatedUser = Depends(require_admin),
    sb: SupabaseClient = Depends(get_supabase),
):
    """Admin-only: create a login in Supabase Auth and provision matching app_users row."""
    try:
        created_auth = await sb.admin_create_user(
            email=body.email,
            password=body.password,
            full_name=body.full_name,
            role=body.role,
        )
    except SupabaseError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    user_id = created_auth.get("id")
    if not user_id:
        raise HTTPException(status_code=500, detail="Supabase Auth did not return user ID")

    try:
        rows = await sb.insert(
            "app_users",
            {
                "id": user_id,
                "full_name": body.full_name,
                "role": body.role,
                "active": True,
            },
            upsert=True,
            on_conflict="id",
        )
    except SupabaseError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return {"user": {**rows[0], "email": body.email}}


@router.patch("/users/{user_id}")
async def update_user(
    user_id: str,
    body: UpdateUserRequest,
    current_admin: AuthenticatedUser = Depends(require_admin),
    sb: SupabaseClient = Depends(get_supabase),
):
    """Admin-only: activate, deactivate, or update role/name of a user."""
    if user_id == current_admin.id and body.active is False:
        raise HTTPException(status_code=400, detail="Cannot deactivate your own active admin session")

    updates = {k: v for k, v in body.model_dump().items() if v is not None}
    if not updates:
        raise HTTPException(status_code=400, detail="No fields to update")

    rows = await sb.update("app_users", {"id": f"eq.{user_id}"}, updates)
    if not rows:
        raise HTTPException(status_code=404, detail="User not found")
    return {"user": rows[0]}
