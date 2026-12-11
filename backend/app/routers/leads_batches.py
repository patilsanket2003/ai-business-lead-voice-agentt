"""Lead sheet parsing, validation, export, and batch lifecycle endpoints."""

from typing import Any, Dict, List, Optional, Set
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, Response, UploadFile
from pydantic import BaseModel, Field

from app.auth import AuthenticatedUser, get_current_user, get_supabase
from app.services.exporter import generate_csv_bytes, generate_pdf_bytes
from app.services.lead_parser import (
    parse_csv_bytes,
    parse_pasted_text,
    parse_pdf_bytes,
    parse_xlsx_bytes,
    validate_lead_rows,
)
from app.supabase_client import SupabaseClient

router = APIRouter(prefix="/api", tags=["leads-batches"])


class ValidateRowsRequest(BaseModel):
    rows: List[Dict[str, Any]]


class CreateBatchRequest(BaseModel):
    name: str = Field(min_length=1, max_length=140)
    rows: List[Dict[str, Any]]
    start_immediately: bool = False


class ExportSheetRequest(BaseModel):
    title: str = "Zodiac Lead Batch"
    rows: List[Dict[str, Any]]


async def _load_dnc_and_existing(
    sb: SupabaseClient,
    current_user: AuthenticatedUser,
) -> tuple[Set[str], Set[str]]:
    dnc_rows = await sb.select("do_not_call", columns="phone")
    lead_filters = None if current_user.role == "admin" else {"owner_id": f"eq.{current_user.id}"}
    lead_rows = await sb.select("leads", columns="phone,do_not_call", filters=lead_filters)
    dnc_set: Set[str] = {r["phone"] for r in dnc_rows if r.get("phone")}
    existing_set: Set[str] = set()
    for r in lead_rows:
        phone = r.get("phone")
        if phone:
            existing_set.add(phone)
            if r.get("do_not_call"):
                dnc_set.add(phone)
    return dnc_set, existing_set


async def _require_batch_access(
    sb: SupabaseClient,
    batch_id: str,
    current_user: AuthenticatedUser,
) -> Dict[str, Any]:
    batches = await sb.select("batches", filters={"id": f"eq.{batch_id}"}, limit=1)
    if not batches:
        raise HTTPException(status_code=404, detail="Batch not found")
    batch = batches[0]
    if current_user.role != "admin" and batch.get("owner_id") != current_user.id:
        raise HTTPException(status_code=403, detail="Access denied for this batch")
    return batch


@router.post("/leads/parse")
async def parse_leads(
    pasted_text: Optional[str] = Form(default=None),
    file: Optional[UploadFile] = File(default=None),
    current_user: AuthenticatedUser = Depends(get_current_user),
    sb: SupabaseClient = Depends(get_supabase),
):
    """Parse pasted text (Excel/Google Sheets) or uploaded CSV/XLSX/PDF and validate rows."""
    raw_rows: List[Dict[str, Any]] = []
    if file is not None:
        content = await file.read()
        fname = (file.filename or "").lower()
        try:
            if fname.endswith(".csv") or fname.endswith(".tsv") or fname.endswith(".txt"):
                raw_rows = parse_csv_bytes(content)
            elif fname.endswith(".xlsx") or fname.endswith(".xls"):
                raw_rows = parse_xlsx_bytes(content)
            elif fname.endswith(".pdf"):
                raw_rows = parse_pdf_bytes(content)
            else:
                raise HTTPException(status_code=400, detail="Unsupported file format. Use CSV, XLSX, or PDF.")
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Failed to parse file: {exc}") from exc
    elif pasted_text:
        raw_rows = parse_pasted_text(pasted_text)
    else:
        raise HTTPException(status_code=400, detail="Provide pasted_text or upload a file")

    dnc_set, existing_set = await _load_dnc_and_existing(sb, current_user)
    validated, counts = validate_lead_rows(raw_rows, dnc_set, existing_set)
    return {"rows": validated, "summary": counts}


@router.post("/leads/validate")
async def revalidate_leads(
    body: ValidateRowsRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
    sb: SupabaseClient = Depends(get_supabase),
):
    """Re-validate edited spreadsheet rows before batch creation."""
    dnc_set, existing_set = await _load_dnc_and_existing(sb, current_user)
    validated, counts = validate_lead_rows(body.rows, dnc_set, existing_set)
    return {"rows": validated, "summary": counts}


def _sheet_matrix(rows: List[Dict[str, Any]]) -> tuple[List[str], List[List[Any]]]:
    headers = ["Name", "Phone", "Email", "Company", "Position", "Location", "Summary", "Status"]
    matrix = [
        [
            r.get("name", ""),
            r.get("phone", ""),
            r.get("email", ""),
            r.get("company", ""),
            r.get("position", ""),
            r.get("location", ""),
            r.get("summary", ""),
            "Skipped" if r.get("skip") else ("Valid" if r.get("valid", True) else "; ".join(r.get("errors", []))),
        ]
        for r in rows
    ]
    return headers, matrix


@router.post("/leads/export/csv")
async def export_batch_csv(
    body: ExportSheetRequest,
    _: AuthenticatedUser = Depends(get_current_user),
):
    headers, matrix = _sheet_matrix(body.rows)
    csv_bytes = generate_csv_bytes(headers, matrix)
    return Response(
        content=csv_bytes,
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="zodiac-batch-sheet.csv"'},
    )


@router.post("/leads/export/pdf")
async def export_batch_pdf(
    body: ExportSheetRequest,
    _: AuthenticatedUser = Depends(get_current_user),
):
    headers, matrix = _sheet_matrix(body.rows)
    pdf_bytes = generate_pdf_bytes(body.title, headers, matrix)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="zodiac-batch-sheet.pdf"'},
    )


@router.get("/batches")
async def list_batches(
    current_user: AuthenticatedUser = Depends(get_current_user),
    sb: SupabaseClient = Depends(get_supabase),
):
    filters = None if current_user.role == "admin" else {"owner_id": f"eq.{current_user.id}"}
    batches = await sb.select("batches", filters=filters, order="created_at.desc", limit=50)
    return {"batches": batches}


@router.post("/batches")
async def create_batch(
    body: CreateBatchRequest,
    request: Request,
    current_user: AuthenticatedUser = Depends(get_current_user),
    sb: SupabaseClient = Depends(get_supabase),
):
    """Create a batch and persist valid, non-skipped, non-DNC leads."""
    dnc_set, existing_set = await _load_dnc_and_existing(sb, current_user)
    active_rows = [r for r in body.rows if not r.get("skip")]
    validated, counts = validate_lead_rows(active_rows, dnc_set, existing_set)
    ready_rows = [r for r in validated if r["valid"]]

    if not ready_rows:
        raise HTTPException(
            status_code=400,
            detail="No valid non-skipped leads to create batch. Fix flagged rows or unskip valid leads.",
        )

    batch_rows = await sb.insert(
        "batches",
        {
            "owner_id": current_user.id,
            "name": body.name,
            "status": "draft",
            "total_leads": len(ready_rows),
        },
    )
    batch = batch_rows[0]

    lead_payload = [
        {
            "batch_id": batch["id"],
            "owner_id": current_user.id,
            "name": r["name"],
            "phone": r["phone"],
            "email": r["email"] or None,
            "company": r["company"] or None,
            "position": r["position"] or None,
            "location": r["location"] or None,
            "summary": r["summary"] or None,
            "extra": r.get("extra") or {},
            "do_not_call": False,
        }
        for r in ready_rows
    ]
    created_leads = await sb.insert("leads", lead_payload)

    # Create initial queued call records so Live Run shows every lead immediately
    call_payload = [
        {
            "lead_id": ld["id"],
            "batch_id": batch["id"],
            "owner_id": current_user.id,
            "status": "queued",
        }
        for ld in created_leads
    ]
    await sb.insert("calls", call_payload)

    if body.start_immediately:
        queue = request.app.state.call_queue
        await queue.start_batch(batch["id"], current_user.id)
        batch["status"] = "running"

    return {"batch": batch, "leads_count": len(created_leads), "validation": counts}


@router.get("/batches/{batch_id}")
async def get_batch_detail(
    batch_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),
    sb: SupabaseClient = Depends(get_supabase),
):
    """Fetch batch metadata, leads, and call statuses + counters for Live Run."""
    batch = await _require_batch_access(sb, batch_id, current_user)

    leads = await sb.select("leads", filters={"batch_id": f"eq.{batch_id}"}, order="created_at.asc")
    calls = await sb.select("calls", filters={"batch_id": f"eq.{batch_id}"}, order="created_at.asc")
    lead_map = {ld["id"]: ld for ld in leads}

    enriched_calls = []
    counters = {
        "total": len(calls) or len(leads),
        "queued": 0,
        "dialing": 0,
        "in_progress": 0,
        "completed": 0,
        "failed": 0,
        "connected": 0,
        "interested": 0,
    }
    for c in calls:
        st = c.get("status", "queued")
        if st in counters:
            counters[st] += 1
        out = c.get("outcome")
        if out in {"interested", "connected", "callback_scheduled"}:
            counters["connected"] += 1
        if out == "interested":
            counters["interested"] += 1
        enriched_calls.append({**c, "lead": lead_map.get(c.get("lead_id"), {})})

    return {"batch": batch, "calls": enriched_calls, "counters": counters}


@router.post("/batches/{batch_id}/start")
async def start_batch(
    batch_id: str,
    request: Request,
    current_user: AuthenticatedUser = Depends(get_current_user),
    sb: SupabaseClient = Depends(get_supabase),
):
    batch = await _require_batch_access(sb, batch_id, current_user)
    owner_id = batch.get("owner_id") or current_user.id
    await request.app.state.call_queue.start_batch(batch_id, owner_id)
    return {"status": "running", "batch_id": batch_id}


@router.post("/batches/{batch_id}/pause")
async def pause_batch(
    batch_id: str,
    request: Request,
    current_user: AuthenticatedUser = Depends(get_current_user),
    sb: SupabaseClient = Depends(get_supabase),
):
    await _require_batch_access(sb, batch_id, current_user)
    await request.app.state.call_queue.pause_batch(batch_id)
    return {"status": "paused", "batch_id": batch_id}


@router.post("/batches/{batch_id}/resume")
async def resume_batch(
    batch_id: str,
    request: Request,
    current_user: AuthenticatedUser = Depends(get_current_user),
    sb: SupabaseClient = Depends(get_supabase),
):
    batch = await _require_batch_access(sb, batch_id, current_user)
    owner_id = batch.get("owner_id") or current_user.id
    await request.app.state.call_queue.resume_batch(batch_id, owner_id)
    return {"status": "running", "batch_id": batch_id}


@router.post("/batches/{batch_id}/stop")
async def stop_batch(
    batch_id: str,
    request: Request,
    current_user: AuthenticatedUser = Depends(get_current_user),
    sb: SupabaseClient = Depends(get_supabase),
):
    await _require_batch_access(sb, batch_id, current_user)
    await request.app.state.call_queue.stop_batch(batch_id)
    return {"status": "stopped", "batch_id": batch_id}

