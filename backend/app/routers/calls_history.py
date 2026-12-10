"""History, per-call profile, signed recording URLs, and Master Leads Sheet endpoints."""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response

from app.auth import AuthenticatedUser, get_current_user, get_supabase
from app.services.call_results import ALLOWED_OUTCOMES, sync_call_recording_from_sarvam
from app.services.exporter import generate_csv_bytes, generate_pdf_bytes
from app.supabase_client import SupabaseClient, SupabaseError

router = APIRouter(prefix="/api", tags=["calls-history"])

SHORT_STATUS_LABELS: Dict[str, str] = {
    "interested": "Interested",
    "not_interested": "Not Interested",
    "connected": "Connected",
    "not_connected": "Not Connected",
    "do_not_call": "Do Not Call",
    "technical_glitch": "Tech Glitch",
    "callback_scheduled": "Callback Set",
    "other": "Other",
}


@router.get("/dashboard/stats")
async def dashboard_stats(
    _: AuthenticatedUser = Depends(get_current_user),
    sb: SupabaseClient = Depends(get_supabase),
):
    """Home page summary: today's call counts, active batch, pending approvals."""
    today_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
    today_calls = await sb.select(
        "calls",
        columns="id,status,outcome,created_at",
        filters={"created_at": f"gte.{today_start}"},
    )
    active_batches = await sb.select(
        "batches",
        columns="id,name,status,total_leads",
        filters={"status": "in.(running,paused)"},
        order="created_at.desc",
        limit=1,
    )
    pending_followups = await sb.select(
        "followups",
        columns="id",
        filters={"status": "eq.pending_approval"},
    )

    connected_today = sum(
        1 for c in today_calls if c.get("outcome") in {"interested", "connected", "callback_scheduled"}
    )
    interested_today = sum(1 for c in today_calls if c.get("outcome") == "interested")

    return {
        "today": {
            "total": len(today_calls),
            "connected": connected_today,
            "interested": interested_today,
        },
        "active_batch": active_batches[0] if active_batches else None,
        "pending_approvals": len(pending_followups),
    }


@router.get("/history")
async def get_history(
    outcome: Optional[str] = Query(default=None),
    date_str: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
    _: AuthenticatedUser = Depends(get_current_user),
    sb: SupabaseClient = Depends(get_supabase),
):
    """Return daily/overall call counts, outcome category counts, and matching call+lead records."""
    calls = await sb.select("calls", order="created_at.desc", limit=1000)
    leads = await sb.select("leads", limit=2000)
    lead_map = {ld["id"]: ld for ld in leads}

    today_prefix = datetime.now(timezone.utc).date().isoformat()
    category_counts: Dict[str, int] = {o: 0 for o in ALLOWED_OUTCOMES}
    today_count = 0

    for c in calls:
        if (c.get("created_at") or "").startswith(today_prefix):
            today_count += 1
        out = c.get("outcome")
        if out in category_counts:
            category_counts[out] += 1

    filtered: List[Dict[str, Any]] = []
    q = (search or "").strip().lower()
    for c in calls:
        if outcome and outcome != "all" and c.get("outcome") != outcome:
            continue
        if date_str and not (c.get("created_at") or "").startswith(date_str):
            continue
        lead = lead_map.get(c.get("lead_id"), {})
        if q:
            haystack = " ".join(
                str(lead.get(k) or "") for k in ("name", "phone", "email", "company", "location")
            ).lower()
            if q not in haystack and q not in str(c.get("outcome_note") or "").lower():
                continue
        filtered.append({**c, "lead": lead})

    return {
        "overall_count": len(calls),
        "today_count": today_count,
        "category_counts": category_counts,
        "items": filtered,
    }


@router.get("/calls/{call_id}")
async def get_call_profile(
    call_id: str,
    request: Request,
    _: AuthenticatedUser = Depends(get_current_user),
    sb: SupabaseClient = Depends(get_supabase),
):
    """Per-call profile: lead info, outcome, transcript, and signed recording URL."""
    calls = await sb.select("calls", filters={"id": f"eq.{call_id}"}, limit=1)
    if not calls:
        raise HTTPException(status_code=404, detail="Call not found")
    call = calls[0]

    # Auto-sync missing recording from Sarvam Analytics if call completed
    if not call.get("recording_path") and call.get("provider_call_id") and call.get("status") == "completed":
        call = await sync_call_recording_from_sarvam(
            call_row=call,
            sb=sb,
            sarvam=request.app.state.sarvam,
            recordings_bucket=request.app.state.settings.recordings_bucket,
        )

    lead: Dict[str, Any] = {}
    if call.get("lead_id"):
        leads = await sb.select("leads", filters={"id": f"eq.{call['lead_id']}"}, limit=1)
        if leads:
            lead = leads[0]

    signed_recording_url: Optional[str] = None
    if call.get("recording_path"):
        bucket = request.app.state.settings.recordings_bucket
        try:
            signed_recording_url = await sb.create_signed_url(
                bucket, call["recording_path"], expires_in=3600
            )
        except SupabaseError:
            signed_recording_url = None

    followups = await sb.select("followups", filters={"call_id": f"eq.{call_id}"}, order="created_at.desc")

    return {
        "call": call,
        "lead": lead,
        "signed_recording_url": signed_recording_url,
        "followups": followups,
    }


@router.post("/calls/{call_id}/sync-recording")
async def sync_call_recording(
    call_id: str,
    request: Request,
    _: AuthenticatedUser = Depends(get_current_user),
    sb: SupabaseClient = Depends(get_supabase),
):
    """Manually fetch and store a call's recording from Sarvam Analytics."""
    calls = await sb.select("calls", filters={"id": f"eq.{call_id}"}, limit=1)
    if not calls:
        raise HTTPException(status_code=404, detail="Call not found")
    call = await sync_call_recording_from_sarvam(
        call_row=calls[0],
        sb=sb,
        sarvam=request.app.state.sarvam,
        recordings_bucket=request.app.state.settings.recordings_bucket,
    )
    signed_url: Optional[str] = None
    if call.get("recording_path"):
        try:
            signed_url = await sb.create_signed_url(
                request.app.state.settings.recordings_bucket, call["recording_path"], expires_in=3600
            )
        except SupabaseError:
            signed_url = None
    return {"call": call, "signed_recording_url": signed_url}


async def _build_master_leads(sb: SupabaseClient) -> List[Dict[str, Any]]:
    leads = await sb.select("leads", order="created_at.desc", limit=2000)
    calls = await sb.select(
        "calls",
        columns="id,lead_id,outcome,callback_at,created_at",
        order="created_at.desc",
        limit=2000,
    )
    latest_call_by_lead: Dict[str, Dict[str, Any]] = {}
    for c in calls:
        lid = c.get("lead_id")
        if lid and lid not in latest_call_by_lead:
            latest_call_by_lead[lid] = c

    rows: List[Dict[str, Any]] = []
    for ld in leads:
        latest = latest_call_by_lead.get(ld["id"], {})
        raw_out = ld.get("last_outcome") or latest.get("outcome") or "pending"
        short_status = SHORT_STATUS_LABELS.get(raw_out, "Pending" if raw_out == "pending" else raw_out[:20])
        rows.append(
            {
                "id": ld["id"],
                "name": ld.get("name") or "",
                "phone": ld.get("phone") or "",
                "email": ld.get("email") or "",
                "company": ld.get("company") or "",
                "location": ld.get("location") or "",
                "short_status": short_status,
                "raw_outcome": raw_out,
                "callback_at": latest.get("callback_at") or "",
                "do_not_call": bool(ld.get("do_not_call")),
                "created_at": ld.get("created_at") or "",
            }
        )
    return rows


@router.get("/master-leads")
async def get_master_leads(
    _: AuthenticatedUser = Depends(get_current_user),
    sb: SupabaseClient = Depends(get_supabase),
):
    rows = await _build_master_leads(sb)
    return {"leads": rows}


@router.get("/master-leads/export/csv")
async def export_master_leads_csv(
    _: AuthenticatedUser = Depends(get_current_user),
    sb: SupabaseClient = Depends(get_supabase),
):
    rows = await _build_master_leads(sb)
    headers = ["Name", "Number", "Email", "Company", "Location", "Status", "Callback Time"]
    matrix = [
        [r["name"], r["phone"], r["email"], r["company"], r["location"], r["short_status"], r["callback_at"]]
        for r in rows
    ]
    return Response(
        content=generate_csv_bytes(headers, matrix),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="zodiac-master-leads.csv"'},
    )


@router.get("/master-leads/export/pdf")
async def export_master_leads_pdf(
    _: AuthenticatedUser = Depends(get_current_user),
    sb: SupabaseClient = Depends(get_supabase),
):
    rows = await _build_master_leads(sb)
    headers = ["Name", "Number", "Email", "Company", "Location", "Status", "Callback Time"]
    matrix = [
        [r["name"], r["phone"], r["email"], r["company"], r["location"], r["short_status"], r["callback_at"]]
        for r in rows
    ]
    return Response(
        content=generate_pdf_bytes("Zodiac HR Consultants — Master Leads Sheet", headers, matrix),
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="zodiac-master-leads.pdf"'},
    )

