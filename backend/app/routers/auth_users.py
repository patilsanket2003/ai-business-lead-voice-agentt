"""Authenticated profile & admin-only user management endpoints."""

from typing import Literal
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, EmailStr, Field

from app.auth import AuthenticatedUser, get_current_user, get_supabase, require_admin
from app.supabase_client import SupabaseClient, SupabaseError

router = APIRouter(prefix="/api", tags=["auth-users"])


class CreateUserRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str = Field(min_length=1, max_length=120)
    role: Literal["admin", "employee"] = "employee"


class UpdateUserRequest(BaseModel):
    active: bool | None = None
    role: Literal["admin", "employee"] | None = None
    full_name: str | None = Field(default=None, min_length=1, max_length=120)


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

