"""History, per-call profile, recording storage/streaming, Master Leads, and Admin employee activity."""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response

from app.auth import AuthenticatedUser, get_current_user, get_supabase, require_admin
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


def _effective_owner(current_user: AuthenticatedUser, requested_owner_id: Optional[str]) -> Optional[str]:
    """Employees only see their own data; Admins see all or a selected user."""
    if current_user.role != "admin":
        return current_user.id
    return requested_owner_id or None


async def _require_call_access(
    sb: SupabaseClient,
    call_id: str,
    current_user: AuthenticatedUser,
) -> Dict[str, Any]:
    calls = await sb.select("calls", filters={"id": f"eq.{call_id}"}, limit=1)
    if not calls:
        raise HTTPException(status_code=404, detail="Call not found")
    call = calls[0]
    if current_user.role != "admin" and call.get("owner_id") != current_user.id:
        raise HTTPException(status_code=403, detail="Access denied for this call")
    return call


async def _owner_name_map(sb: SupabaseClient) -> Dict[str, Dict[str, Any]]:
    users = await sb.select("app_users", columns="id,full_name,role,active")
    return {u["id"]: u for u in users}


@router.get("/dashboard/stats")
async def dashboard_stats(
    current_user: AuthenticatedUser = Depends(get_current_user),
    sb: SupabaseClient = Depends(get_supabase),
):
    """Home page summary strictly scoped to the employee, or organization-wide for admin."""
    today_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
    call_filters: Dict[str, str] = {"created_at": f"gte.{today_start}"}
    batch_filters: Dict[str, str] = {"status": "in.(running,paused)"}
    if current_user.role != "admin":
        call_filters["owner_id"] = f"eq.{current_user.id}"
        batch_filters["owner_id"] = f"eq.{current_user.id}"

    today_calls = await sb.select("calls", columns="id,status,outcome,created_at", filters=call_filters)
    active_batches = await sb.select(
        "batches",
        columns="id,name,status,total_leads",
        filters=batch_filters,
        order="created_at.desc",
        limit=1,
    )

    pending_followups = await sb.select(
        "followups", columns="id,lead_id", filters={"status": "eq.pending_approval"}
    )
    if current_user.role != "admin":
        my_leads = await sb.select("leads", columns="id", filters={"owner_id": f"eq.{current_user.id}"})
        my_lead_ids = {ld["id"] for ld in my_leads}
        pending_followups = [f for f in pending_followups if f.get("lead_id") in my_lead_ids]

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
    owner_id: Optional[str] = Query(default=None),
    current_user: AuthenticatedUser = Depends(get_current_user),
    sb: SupabaseClient = Depends(get_supabase),
):
    """Return call counts, 8 category counts, and filtered calls strictly scoped by role/owner."""
    effective_owner = _effective_owner(current_user, owner_id)
    call_filters = {"owner_id": f"eq.{effective_owner}"} if effective_owner else None
    lead_filters = {"owner_id": f"eq.{effective_owner}"} if effective_owner else None

    calls = await sb.select("calls", filters=call_filters, order="created_at.desc", limit=1000)
    leads = await sb.select("leads", filters=lead_filters, limit=2000)
    lead_map = {ld["id"]: ld for ld in leads}
    owners_map = await _owner_name_map(sb) if current_user.role == "admin" else {}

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
        owner_info = owners_map.get(c.get("owner_id") or "", {})
        if q:
            haystack = " ".join(
                str(lead.get(k) or "") for k in ("name", "phone", "email", "company", "location")
            ).lower()
            if (
                q not in haystack
                and q not in str(c.get("outcome_note") or "").lower()
                and q not in str(owner_info.get("full_name") or "").lower()
            ):
                continue
        filtered.append(
            {
                **c,
                "lead": lead,
                "owner_name": owner_info.get("full_name", ""),
                "owner_role": owner_info.get("role", ""),
            }
        )

    return {
        "overall_count": len(calls),
        "today_count": today_count,
        "category_counts": category_counts,
        "items": filtered,
    }


@router.get("/admin/employee-activity")
async def get_employee_activity(
    _: AuthenticatedUser = Depends(require_admin),
    sb: SupabaseClient = Depends(get_supabase),
):
    """Admin-only: per-user activity summary across batches, calls, outcomes, and follow-ups."""
    profiles = await sb.select("app_users", order="created_at.asc")
    try:
        auth_users = await sb.admin_list_users()
        email_map = {u["id"]: u.get("email", "") for u in auth_users}
    except SupabaseError:
        email_map = {}

    batches = await sb.select("batches", columns="id,owner_id,status,total_leads,created_at", limit=1000)
    calls = await sb.select(
        "calls",
        columns="id,owner_id,lead_id,status,outcome,duration_seconds,recording_path,created_at",
        order="created_at.desc",
        limit=3000,
    )
    followups = await sb.select("followups", columns="id,lead_id,status", limit=3000)
    leads = await sb.select("leads", columns="id,owner_id", limit=3000)
    lead_owner_map = {ld["id"]: ld.get("owner_id") for ld in leads}

    summaries: List[Dict[str, Any]] = []
    for prof in profiles:
        uid = prof["id"]
        user_batches = [b for b in batches if b.get("owner_id") == uid]
        user_calls = [c for c in calls if c.get("owner_id") == uid]
        user_followups = [f for f in followups if lead_owner_map.get(f.get("lead_id")) == uid]

        outcome_counts: Dict[str, int] = {o: 0 for o in ALLOWED_OUTCOMES}
        for c in user_calls:
            out = c.get("outcome")
            if out in outcome_counts:
                outcome_counts[out] += 1

        summaries.append(
            {
                "user_id": uid,
                "full_name": prof.get("full_name") or email_map.get(uid, "User"),
                "email": email_map.get(uid, ""),
                "role": prof.get("role", "employee"),
                "active": bool(prof.get("active", False)),
                "batches_count": len(user_batches),
                "calls_total": len(user_calls),
                "connected": outcome_counts["connected"] + outcome_counts["interested"] + outcome_counts["callback_scheduled"],
                "interested": outcome_counts["interested"],
                "callback_scheduled": outcome_counts["callback_scheduled"],
                "not_interested": outcome_counts["not_interested"],
                "do_not_call": outcome_counts["do_not_call"],
                "followups_sent": sum(1 for f in user_followups if f.get("status") == "sent"),
                "followups_pending": sum(1 for f in user_followups if f.get("status") == "pending_approval"),
                "last_call_at": user_calls[0]["created_at"] if user_calls else None,
            }
        )

    return {"employees": summaries}


@router.post("/calls/sync-missing-recordings")
async def sync_missing_recordings(
    request: Request,
    current_user: AuthenticatedUser = Depends(get_current_user),
    sb: SupabaseClient = Depends(get_supabase),
):
    """Fetch and persist any missing Sarvam WAV recordings into Supabase Storage."""
    filters: Dict[str, str] = {"status": "eq.completed"}
    if current_user.role != "admin":
        filters["owner_id"] = f"eq.{current_user.id}"

    calls = await sb.select("calls", filters=filters, order="created_at.desc", limit=100)
    synced = 0
    for call in calls:
        if not call.get("recording_path") and call.get("provider_call_id") and call.get("duration_seconds"):
            updated = await sync_call_recording_from_sarvam(
                call_row=call,
                sb=sb,
                sarvam=request.app.state.sarvam,
                recordings_bucket=request.app.state.settings.recordings_bucket,
            )
            if updated.get("recording_path"):
                synced += 1

    return {"synced_count": synced}


@router.get("/calls/{call_id}")
async def get_call_profile(
    call_id: str,
    request: Request,
    current_user: AuthenticatedUser = Depends(get_current_user),
    sb: SupabaseClient = Depends(get_supabase),
):
    """Per-call profile: lead info, outcome, transcript, and private recording playback."""
    call = await _require_call_access(sb, call_id, current_user)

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
    stream_recording_url: Optional[str] = None
    if call.get("recording_path"):
        stream_recording_url = f"/api/calls/{call_id}/recording"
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
        "stream_recording_url": stream_recording_url,
        "followups": followups,
    }


@router.get("/calls/{call_id}/recording")
async def stream_call_recording(
    call_id: str,
    request: Request,
    range_header: Optional[str] = Header(default=None, alias="Range"),
    current_user: AuthenticatedUser = Depends(get_current_user),
    sb: SupabaseClient = Depends(get_supabase),
):
    """Stream stored WAV/MP3 audio from our private Supabase bucket with HTTP Range support."""
    call = await _require_call_access(sb, call_id, current_user)
    bucket = request.app.state.settings.recordings_bucket

    if not call.get("recording_path") and call.get("provider_call_id"):
        call = await sync_call_recording_from_sarvam(
            call_row=call,
            sb=sb,
            sarvam=request.app.state.sarvam,
            recordings_bucket=bucket,
        )

    rec_path = call.get("recording_path")
    if not rec_path:
        raise HTTPException(status_code=404, detail="No recording available for this call")

    try:
        audio_bytes = await sb.download_bytes(bucket, rec_path)
    except SupabaseError as exc:
        raise HTTPException(status_code=404, detail=f"Recording file missing in storage: {exc}") from exc

    media_type = "audio/mpeg" if rec_path.lower().endswith(".mp3") else "audio/wav"
    total_len = len(audio_bytes)

    if range_header and range_header.startswith("bytes="):
        spec = range_header[6:].strip().split(",")[0]
        start_s, _, end_s = spec.partition("-")
        try:
            start = int(start_s) if start_s else 0
            end = int(end_s) if end_s else total_len - 1
            start = max(0, min(start, total_len - 1))
            end = max(start, min(end, total_len - 1))
        except ValueError:
            start, end = 0, total_len - 1
        chunk = audio_bytes[start : end + 1]
        return Response(
            content=chunk,
            status_code=206,
            media_type=media_type,
            headers={
                "Content-Range": f"bytes {start}-{end}/{total_len}",
                "Accept-Ranges": "bytes",
                "Content-Length": str(len(chunk)),
                "Cache-Control": "private, max-age=300",
            },
        )

    return Response(
        content=audio_bytes,
        media_type=media_type,
        headers={
            "Accept-Ranges": "bytes",
            "Content-Length": str(total_len),
            "Cache-Control": "private, max-age=300",
        },
    )


@router.post("/calls/{call_id}/sync-recording")
async def sync_call_recording(
    call_id: str,
    request: Request,
    current_user: AuthenticatedUser = Depends(get_current_user),
    sb: SupabaseClient = Depends(get_supabase),
):
    """Manually fetch and store a call's recording from Sarvam Analytics."""
    existing = await _require_call_access(sb, call_id, current_user)
    call = await sync_call_recording_from_sarvam(
        call_row=existing,
        sb=sb,
        sarvam=request.app.state.sarvam,
        recordings_bucket=request.app.state.settings.recordings_bucket,
    )
    signed_url: Optional[str] = None
    stream_url: Optional[str] = None
    if call.get("recording_path"):
        stream_url = f"/api/calls/{call_id}/recording"
        try:
            signed_url = await sb.create_signed_url(
                request.app.state.settings.recordings_bucket, call["recording_path"], expires_in=3600
            )
        except SupabaseError:
            signed_url = None
    return {
        "call": call,
        "signed_recording_url": signed_url,
        "stream_recording_url": stream_url,
    }


async def _build_master_leads(
    sb: SupabaseClient,
    effective_owner: Optional[str],
    include_owner_names: bool,
) -> List[Dict[str, Any]]:
    lead_filters = {"owner_id": f"eq.{effective_owner}"} if effective_owner else None
    call_filters = {"owner_id": f"eq.{effective_owner}"} if effective_owner else None

    leads = await sb.select("leads", filters=lead_filters, order="created_at.desc", limit=2000)
    calls = await sb.select(
        "calls",
        columns="id,lead_id,outcome,callback_at,created_at",
        filters=call_filters,
        order="created_at.desc",
        limit=2000,
    )
    owners_map = await _owner_name_map(sb) if include_owner_names else {}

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
        owner_info = owners_map.get(ld.get("owner_id") or "", {})
        rows.append(
            {
                "id": ld["id"],
                "owner_id": ld.get("owner_id") or "",
                "owner_name": owner_info.get("full_name", ""),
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
    owner_id: Optional[str] = Query(default=None),
    current_user: AuthenticatedUser = Depends(get_current_user),
    sb: SupabaseClient = Depends(get_supabase),
):
    effective_owner = _effective_owner(current_user, owner_id)
    rows = await _build_master_leads(sb, effective_owner, include_owner_names=(current_user.role == "admin"))
    return {"leads": rows}


@router.get("/master-leads/export/csv")
async def export_master_leads_csv(
    owner_id: Optional[str] = Query(default=None),
    current_user: AuthenticatedUser = Depends(get_current_user),
    sb: SupabaseClient = Depends(get_supabase),
):
    effective_owner = _effective_owner(current_user, owner_id)
    rows = await _build_master_leads(sb, effective_owner, include_owner_names=(current_user.role == "admin"))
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
    owner_id: Optional[str] = Query(default=None),
    current_user: AuthenticatedUser = Depends(get_current_user),
    sb: SupabaseClient = Depends(get_supabase),
):
    effective_owner = _effective_owner(current_user, owner_id)
    rows = await _build_master_leads(sb, effective_owner, include_owner_names=(current_user.role == "admin"))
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
