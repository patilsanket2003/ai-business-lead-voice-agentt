"""Settings, message templates, and Do Not Call management endpoints."""

from typing import Any, Dict, Literal, Optional
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.auth import AuthenticatedUser, get_current_user, get_supabase, require_admin
from app.services.lead_parser import normalize_indian_phone
from app.supabase_client import SupabaseClient

router = APIRouter(prefix="/api", tags=["settings"])

DEFAULT_SETTINGS: Dict[str, Any] = {
    "company_name": "Zodiac HR Consultants",
    "agent_name": "Zodiac Voice Assistant",
    "max_concurrent_calls": 4,
    "daily_call_cap": 100,
    "followup_mode": "approval",
    "calling_hours": {"start": "09:30", "end": "19:30", "timezone": "Asia/Kolkata"},
}


class SettingsUpdateRequest(BaseModel):
    company_name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    agent_name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    sarvam_app_version: Optional[int] = Field(default=None, ge=1, le=999)
    max_concurrent_calls: Optional[int] = Field(default=None, ge=1, le=4)
    daily_call_cap: Optional[int] = Field(default=None, ge=1, le=500)
    followup_mode: Optional[Literal["auto", "approval"]] = None
    calling_hours: Optional[Dict[str, str]] = None


class TemplatePayload(BaseModel):
    outcome: str = Field(min_length=1, max_length=50)
    channel: Literal["email", "whatsapp"]
    subject: Optional[str] = None
    body: str = Field(min_length=1)
    active: bool = True


class DncPayload(BaseModel):
    phone: str
    reason: str = "Added manually"


@router.get("/settings")
async def get_app_settings(
    request: Request,
    _: AuthenticatedUser = Depends(get_current_user),
    sb: SupabaseClient = Depends(get_supabase),
):
    """Fetch application settings merged with defaults."""
    rows = await sb.select("settings", columns="key,value")
    merged = dict(DEFAULT_SETTINGS)
    merged["sarvam_app_version"] = request.app.state.settings.sarvam_app_version
    for row in rows:
        merged[row["key"]] = row["value"]
    return {"settings": merged}


@router.put("/settings")
async def update_app_settings(
    body: SettingsUpdateRequest,
    request: Request,
    _: AuthenticatedUser = Depends(require_admin),
    sb: SupabaseClient = Depends(get_supabase),
):
    """Update one or more settings keys in Supabase."""
    updates = {k: v for k, v in body.model_dump().items() if v is not None}
    if not updates:
        raise HTTPException(status_code=400, detail="No settings supplied")

    payload = [{"key": k, "value": v} for k, v in updates.items()]
    await sb.insert("settings", payload, upsert=True, on_conflict="key")
    rows = await sb.select("settings", columns="key,value")
    merged = dict(DEFAULT_SETTINGS)
    merged["sarvam_app_version"] = request.app.state.settings.sarvam_app_version
    for row in rows:
        merged[row["key"]] = row["value"]
    return {"settings": merged}


@router.get("/templates")
async def list_templates(
    _: AuthenticatedUser = Depends(get_current_user),
    sb: SupabaseClient = Depends(get_supabase),
):
    rows = await sb.select("message_templates", order="outcome.asc,channel.asc")
    return {"templates": rows}


@router.post("/templates")
async def create_template(
    body: TemplatePayload,
    _: AuthenticatedUser = Depends(require_admin),
    sb: SupabaseClient = Depends(get_supabase),
):
    rows = await sb.insert("message_templates", body.model_dump())
    return {"template": rows[0]}


@router.put("/templates/{template_id}")
async def update_template(
    template_id: str,
    body: TemplatePayload,
    _: AuthenticatedUser = Depends(require_admin),
    sb: SupabaseClient = Depends(get_supabase),
):
    rows = await sb.update("message_templates", {"id": f"eq.{template_id}"}, body.model_dump())
    if not rows:
        raise HTTPException(status_code=404, detail="Template not found")
    return {"template": rows[0]}


@router.delete("/templates/{template_id}")
async def delete_template(
    template_id: str,
    _: AuthenticatedUser = Depends(require_admin),
    sb: SupabaseClient = Depends(get_supabase),
):
    await sb.delete("message_templates", {"id": f"eq.{template_id}"})
    return {"deleted": True}


@router.get("/dnc")
async def list_dnc(
    _: AuthenticatedUser = Depends(get_current_user),
    sb: SupabaseClient = Depends(get_supabase),
):
    rows = await sb.select("do_not_call", order="created_at.desc", limit=500)
    return {"do_not_call": rows}


@router.post("/dnc")
async def add_dnc(
    body: DncPayload,
    current_user: AuthenticatedUser = Depends(require_admin),
    sb: SupabaseClient = Depends(get_supabase),
):
    norm = normalize_indian_phone(body.phone)
    if not norm:
        raise HTTPException(status_code=400, detail="Invalid phone number")
    rows = await sb.insert(
        "do_not_call",
        {"phone": norm, "reason": body.reason, "added_by": current_user.id},
        upsert=True,
        on_conflict="phone",
    )
    await sb.update("leads", {"phone": f"eq.{norm}"}, {"do_not_call": True})
    return {"entry": rows[0]}


@router.delete("/dnc/{phone}")
async def remove_dnc(
    phone: str,
    _: AuthenticatedUser = Depends(require_admin),
    sb: SupabaseClient = Depends(get_supabase),
):
    await sb.delete("do_not_call", {"phone": f"eq.{phone}"})
    return {"deleted": True}

