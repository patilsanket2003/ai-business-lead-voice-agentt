"""Sarvam Voice Agents webhook receiver secured by SARVAM_WEBHOOK_SECRET."""

import logging
from typing import Optional
from fastapi import APIRouter, BackgroundTasks, Header, HTTPException, Query, Request, status

from app.services.call_results import process_sarvam_result, verify_sarvam_webhook

router = APIRouter(prefix="/api", tags=["sarvam-webhook"])
logger = logging.getLogger(__name__)


async def _run_followup_safely(request: Request, call_id: str) -> None:
    try:
        graph = request.app.state.followup_graph
        await graph.ainvoke({"call_id": call_id})
    except Exception:
        logger.exception("LangGraph post-call followup failed for call_id=%s", call_id)


@router.post("/sarvam/webhook")
async def receive_sarvam_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
    sarvam_signature: Optional[str] = Header(default=None, alias="Sarvam-Signature"),
    sarvam_timestamp: Optional[str] = Header(default=None, alias="Sarvam-Timestamp"),
    x_webhook_secret: Optional[str] = Header(default=None, alias="X-Webhook-Secret"),
    secret: Optional[str] = Query(default=None),
):
    """Receive Sarvam call completion payload, persist result, and trigger LangGraph follow-up."""
    raw_body = await request.body()
    settings = request.app.state.settings

    if not verify_sarvam_webhook(
        signing_secret=settings.sarvam_webhook_secret,
        raw_body=raw_body,
        signature_header=sarvam_signature,
        timestamp_header=sarvam_timestamp,
        header_secret=x_webhook_secret,
        query_secret=secret,
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid Sarvam webhook signature or secret",
        )

    try:
        payload = await request.json()
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Invalid JSON payload") from exc

    updated_call = await process_sarvam_result(
        payload=payload,
        sb=request.app.state.supabase,
        sarvam=request.app.state.sarvam,
        recordings_bucket=settings.recordings_bucket,
    )

    if updated_call and updated_call.get("id"):
        background_tasks.add_task(_run_followup_safely, request, updated_call["id"])

    return {"received": True, "call_id": updated_call.get("id") if updated_call else None}

