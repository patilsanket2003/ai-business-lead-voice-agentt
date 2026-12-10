"""Sarvam Voice Agents webhook receiver secured by SARVAM_WEBHOOK_SECRET."""

import asyncio
import logging
from typing import Optional
from fastapi import APIRouter, BackgroundTasks, Header, HTTPException, Query, Request, status

from app.services.call_results import (
    process_sarvam_result,
    sync_call_recording_from_sarvam,
    verify_sarvam_webhook,
)

router = APIRouter(prefix="/api", tags=["sarvam-webhook"])
logger = logging.getLogger(__name__)


async def _post_call_background(request: Request, call_id: str, needs_recording: bool) -> None:
    """Run LangGraph follow-ups and deferred Sarvam recording backfill without blocking webhook 200."""
    try:
        graph = request.app.state.followup_graph
        await graph.ainvoke({"call_id": call_id})
    except Exception:
        logger.exception("LangGraph post-call followup failed for call_id=%s", call_id)

    if needs_recording:
        sb = request.app.state.supabase
        sarvam = request.app.state.sarvam
        bucket = request.app.state.settings.recordings_bucket
        for wait_s in (8.0, 15.0):
            await asyncio.sleep(wait_s)
            try:
                rows = await sb.select("calls", filters={"id": f"eq.{call_id}"}, limit=1)
                if not rows or rows[0].get("recording_path"):
                    break
                updated = await sync_call_recording_from_sarvam(rows[0], sb, sarvam, bucket)
                if updated.get("recording_path"):
                    break
            except Exception:
                logger.exception("Background recording backfill failed for call_id=%s", call_id)


@router.post("/sarvam/webhook")
async def receive_sarvam_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
    sarvam_signature: Optional[str] = Header(default=None, alias="Sarvam-Signature"),
    sarvam_timestamp: Optional[str] = Header(default=None, alias="Sarvam-Timestamp"),
    x_webhook_secret: Optional[str] = Header(default=None, alias="X-Webhook-Secret"),
    secret: Optional[str] = Query(default=None),
):
    """Receive Sarvam call completion payload, persist result, and trigger background follow-up."""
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
        needs_recording = (
            not updated_call.get("recording_path")
            and bool(updated_call.get("provider_call_id"))
            and updated_call.get("status") == "completed"
        )
        background_tasks.add_task(
            _post_call_background, request, updated_call["id"], needs_recording
        )

    return {"received": True, "call_id": updated_call.get("id") if updated_call else None}
