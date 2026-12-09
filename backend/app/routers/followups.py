"""Follow-ups approval, edit, reject, and retry endpoints."""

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


@router.get("/followups")
async def list_followups(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    _: AuthenticatedUser = Depends(get_current_user),
    sb: SupabaseClient = Depends(get_supabase),
):
    """List follow-ups enriched with lead details."""
    filters = {"status": f"eq.{status_filter}"} if status_filter else None
    rows = await sb.select("followups", filters=filters, order="created_at.desc", limit=300)
    leads = await sb.select("leads", columns="id,name,phone,email,company,do_not_call", limit=2000)
    lead_map = {ld["id"]: ld for ld in leads}
    return {
        "followups": [{**r, "lead": lead_map.get(r.get("lead_id"), {})} for r in rows]
    }


@router.post("/followups/{followup_id}/approve")
async def approve_followup(
    followup_id: str,
    body: ApproveFollowupRequest,
    request: Request,
    _: AuthenticatedUser = Depends(get_current_user),
    sb: SupabaseClient = Depends(get_supabase),
):
    """Approve (with optional inline edits) and send follow-up via SMTP or WhatsApp."""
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
    _: AuthenticatedUser = Depends(get_current_user),
    sb: SupabaseClient = Depends(get_supabase),
):
    rows = await sb.update(
        "followups",
        {"id": f"eq.{followup_id}"},
        {"status": "cancelled", "error": "Rejected by admin"},
    )
    if not rows:
        raise HTTPException(status_code=404, detail="Follow-up not found")
    return {"followup": rows[0]}


@router.post("/followups/{followup_id}/retry")
async def retry_followup(
    followup_id: str,
    request: Request,
    _: AuthenticatedUser = Depends(get_current_user),
    sb: SupabaseClient = Depends(get_supabase),
):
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

