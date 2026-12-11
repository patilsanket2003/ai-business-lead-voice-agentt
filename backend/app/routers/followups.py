"""Follow-ups approval, edit, reject, and retry endpoints with per-user isolation."""

from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel

from app.auth import AuthenticatedUser, get_current_user, get_supabase
from app.services.followup_graph import execute_followup_record
from app.supabase_client import SupabaseClient

router = APIRouter(prefix="/api", tags=["followups"])


class ApproveFollowupRequest(BaseModel):
    subject: Optional[str] = None
    body: Optional[str] = None


async def _require_followup_access(
    sb: SupabaseClient,
    followup_id: str,
    current_user: AuthenticatedUser,
) -> dict:
    rows = await sb.select("followups", filters={"id": f"eq.{followup_id}"}, limit=1)
    if not rows:
        raise HTTPException(status_code=404, detail="Follow-up not found")
    item = rows[0]
    if current_user.role == "admin":
        return item

    owner_id = None
    if item.get("lead_id"):
        leads = await sb.select("leads", columns="owner_id", filters={"id": f"eq.{item['lead_id']}"}, limit=1)
        if leads:
            owner_id = leads[0].get("owner_id")
    if not owner_id and item.get("call_id"):
        calls = await sb.select("calls", columns="owner_id", filters={"id": f"eq.{item['call_id']}"}, limit=1)
        if calls:
            owner_id = calls[0].get("owner_id")
    if owner_id != current_user.id:
        raise HTTPException(status_code=403, detail="Access denied for this follow-up")
    return item


@router.get("/followups")
async def list_followups(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    owner_id: Optional[str] = Query(default=None),
    current_user: AuthenticatedUser = Depends(get_current_user),
    sb: SupabaseClient = Depends(get_supabase),
):
    """List follow-ups strictly scoped to the employee, or all (filterable) for admin."""
    effective_owner = owner_id if current_user.role == "admin" else current_user.id

    lead_filters = {"owner_id": f"eq.{effective_owner}"} if effective_owner else None
    leads = await sb.select(
        "leads",
        columns="id,owner_id,name,phone,email,company,do_not_call",
        filters=lead_filters,
        limit=2000,
    )
    lead_map = {ld["id"]: ld for ld in leads}

    filters = {"status": f"eq.{status_filter}"} if status_filter else None
    rows = await sb.select("followups", filters=filters, order="created_at.desc", limit=300)

    if effective_owner:
        rows = [r for r in rows if r.get("lead_id") in lead_map]

    return {
        "followups": [{**r, "lead": lead_map.get(r.get("lead_id"), {})} for r in rows]
    }


@router.post("/followups/{followup_id}/approve")
async def approve_followup(
    followup_id: str,
    body: ApproveFollowupRequest,
    request: Request,
    current_user: AuthenticatedUser = Depends(get_current_user),
    sb: SupabaseClient = Depends(get_supabase),
):
    """Approve (with optional inline edits) and send follow-up via SMTP or owner's WhatsApp."""
    await _require_followup_access(sb, followup_id, current_user)
    try:
        updated = await execute_followup_record(
            followup_id=followup_id,
            sb=sb,
            settings=request.app.state.settings,
            wa_client=request.app.state.whatsapp,
            override_subject=body.subject,
            override_body=body.body,
        )
        return {"followup": updated}
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/followups/{followup_id}/reject")
async def reject_followup(
    followup_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),
    sb: SupabaseClient = Depends(get_supabase),
):
    await _require_followup_access(sb, followup_id, current_user)
    rows = await sb.update(
        "followups",
        {"id": f"eq.{followup_id}"},
        {"status": "cancelled", "error": f"Rejected by {current_user.full_name or current_user.role}"},
    )
    if not rows:
        raise HTTPException(status_code=404, detail="Follow-up not found")
    return {"followup": rows[0]}


@router.post("/followups/{followup_id}/retry")
async def retry_followup(
    followup_id: str,
    request: Request,
    current_user: AuthenticatedUser = Depends(get_current_user),
    sb: SupabaseClient = Depends(get_supabase),
):
    await _require_followup_access(sb, followup_id, current_user)
    try:
        updated = await execute_followup_record(
            followup_id=followup_id,
            sb=sb,
            settings=request.app.state.settings,
            wa_client=request.app.state.whatsapp,
        )
        return {"followup": updated}
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
