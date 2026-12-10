"""Webhook signature verification, outcome mapping, and call result persistence."""

import asyncio
import hashlib
import hmac
import logging
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
import re

from app.services.sarvam_client import SarvamApiError, SarvamClient
from app.supabase_client import SupabaseClient, SupabaseError

logger = logging.getLogger(__name__)

ALLOWED_OUTCOMES = (
    "interested",
    "not_interested",
    "connected",
    "not_connected",
    "do_not_call",
    "technical_glitch",
    "callback_scheduled",
    "other",
)


def verify_sarvam_webhook(
    signing_secret: str,
    raw_body: bytes,
    signature_header: Optional[str],
    timestamp_header: Optional[str],
    header_secret: Optional[str],
    query_secret: Optional[str],
    max_age_seconds: int = 300,
) -> bool:
    """Verify Sarvam webhook using HMAC-SHA256 headers or shared secret fallback.

    1. When Sarvam-Signature and Sarvam-Timestamp are present (stored webhook_config),
       verify sha256=HMAC(secret, "<timestamp>.<body>") and timestamp freshness.
    2. Otherwise verify X-Webhook-Secret header or ?secret= query parameter against
       SARVAM_WEBHOOK_SECRET (for inline Instant Outbound webhook URLs).
    """
    if not signing_secret:
        return True

    if signature_header and timestamp_header:
        try:
            ts = int(timestamp_header)
        except ValueError:
            return False
        if abs(time.time() - ts) > max_age_seconds:
            return False
        expected_hex = hmac.new(
            signing_secret.encode("utf-8"),
            f"{timestamp_header}.".encode("utf-8") + raw_body,
            hashlib.sha256,
        ).hexdigest()
        return hmac.compare_digest(f"sha256={expected_hex}", signature_header.strip())

    candidate = header_secret or query_secret or ""
    if candidate:
        return hmac.compare_digest(signing_secret, candidate)

    return False


def format_transcript(turns: Optional[List[Dict[str, Any]]]) -> Tuple[str, Optional[List[Dict[str, Any]]]]:
    """Convert Sarvam transcript turns into readable plain text and normalized JSON."""
    if not turns:
        return "", None
    lines: List[str] = []
    normalized: List[Dict[str, Any]] = []
    for idx, turn in enumerate(turns, start=1):
        role = str(turn.get("role") or "unknown").lower()
        text = str(turn.get("en_text") or turn.get("content") or turn.get("text") or "").strip()
        if not text:
            continue
        speaker = "Agent" if role in {"agent", "assistant"} else "Lead"
        lines.append(f"{speaker}: {text}")
        normalized.append({"turn": idx, "role": role, "text": text})
    return "\n".join(lines), normalized or None


def map_call_outcome(payload: Dict[str, Any], transcript_text: str) -> Tuple[str, str]:
    """Deterministically map Sarvam webhook payload + variables to one of 8 allowed outcomes.

    Priority order:
    do_not_call -> callback_scheduled -> interested -> not_interested ->
    technical_glitch -> not_connected -> connected -> other
    """
    raw_status = str(payload.get("status") or payload.get("connectivity_status") or "").lower()
    failure_reason = str(payload.get("failure_reason") or "").strip()
    vars_dict: Dict[str, Any] = {}
    for key in ("final_agent_variables", "output_agent_variables"):
        v = payload.get(key)
        if isinstance(v, dict):
            vars_dict.update(v)

    disposition = str(
        vars_dict.get("call_disposition")
        or vars_dict.get("disposition")
        or vars_dict.get("outcome")
        or ""
    ).lower().strip()
    callback_val = str(vars_dict.get("callback_time") or vars_dict.get("callback_at") or "").strip()
    lower_tx = transcript_text.lower()

    # 1. Do Not Call
    dnc_phrases = ("do not call", "don't call", "stop calling", "remove my number", "dnd")
    if (
        disposition in {"dnd", "dnd_request", "do_not_call", "opt_out"}
        or "ndnc" in failure_reason.lower()
        or any(p in lower_tx for p in dnc_phrases)
    ):
        return "do_not_call", failure_reason or "Lead requested Do Not Call"

    # 2. Not Connected / Technical Glitch from telephony status
    if raw_status in {"no_answer", "busy", "unanswered", "not_connected"}:
        return "not_connected", f"Telephony status: {raw_status}"
    if raw_status in {"failed", "error"} or failure_reason:
        if any(tok in failure_reason.lower() for tok in ("invalid", "unreachable", "busy", "no answer")):
            return "not_connected", failure_reason
        return "technical_glitch", failure_reason or "Call failed"

    # 3. Callback Scheduled
    if disposition in {"callback", "callback_scheduled", "call_back"} or callback_val:
        return "callback_scheduled", f"Callback requested: {callback_val or 'see transcript'}"

    # 4. Interested
    if disposition in {"interested", "qualified", "hot", "positive"}:
        return "interested", str(vars_dict.get("outcome_note") or "Lead expressed interest")

    # 5. Not Interested
    if disposition in {"not_interested", "declined", "rejected"}:
        return "not_interested", str(vars_dict.get("outcome_note") or "Lead not interested")

    # 6. Connected (conversation occurred)
    if raw_status == "connected" or len(transcript_text) > 0:
        if disposition in {"other", "wrong_person"} or vars_dict.get("needs_review"):
            return "other", str(vars_dict.get("other_reason") or disposition or "Needs review")
        return "connected", "Call connected"

    return "other", "Unknown outcome"


def parse_callback_iso(raw_val: Any) -> Optional[str]:
    """Attempt to parse an ISO timestamp if present in variables."""
    if not raw_val:
        return None
    text = str(raw_val).strip()
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return dt.isoformat()
    except ValueError:
        return None


async def process_sarvam_result(
    payload: Dict[str, Any],
    sb: SupabaseClient,
    sarvam: SarvamClient,
    recordings_bucket: str,
) -> Optional[Dict[str, Any]]:
    """Persist call result, transcript, recording to Supabase, and enforce DNC."""
    webhook_cfg = payload.get("webhook_config") or {}
    metadata = payload.get("metadata") or webhook_cfg.get("metadata") or {}
    call_id = metadata.get("call_id")
    attempt_id = payload.get("attempt_id")
    interaction_id = payload.get("interaction_id")

    call_row: Optional[Dict[str, Any]] = None
    if call_id:
        rows = await sb.select("calls", filters={"id": f"eq.{call_id}"}, limit=1)
        if rows:
            call_row = rows[0]
    if not call_row and attempt_id:
        rows = await sb.select("calls", filters={"provider_call_id": f"eq.{attempt_id}"}, limit=1)
        if rows:
            call_row = rows[0]

    if not call_row:
        logger.warning("Webhook received for unknown call: attempt_id=%s", attempt_id)
        return None

    call_id = call_row["id"]
    lead_id = call_row.get("lead_id")

    # Transcript: prefer webhook turns; fallback to Analytics API if interaction_id present
    raw_turns = payload.get("interaction_transcript")
    if not raw_turns and interaction_id and sarvam.org_id and sarvam.workspace_id:
        try:
            tx_resp = await sarvam.get_transcript(interaction_id)
            raw_turns = tx_resp.get("messages")
        except SarvamApiError as exc:
            logger.warning("Analytics transcript fetch skipped/failed: %s", exc)

    transcript_text, transcript_json = format_transcript(raw_turns)
    outcome, outcome_note = map_call_outcome(payload, transcript_text)
    if outcome not in ALLOWED_OUTCOMES:
        outcome = "other"

    raw_status = str(payload.get("status") or payload.get("connectivity_status") or "").lower()
    final_call_status = "failed" if raw_status in {"failed", "error"} else "completed"

    vars_dict: Dict[str, Any] = {}
    for key in ("final_agent_variables", "output_agent_variables"):
        v = payload.get(key)
        if isinstance(v, dict):
            vars_dict.update(v)
    callback_at = parse_callback_iso(vars_dict.get("callback_time") or vars_dict.get("callback_at"))

    duration_raw = payload.get("duration")
    duration_seconds = int(round(float(duration_raw))) if duration_raw is not None else None

    # Download & store recording in private Supabase bucket
    recording_url = payload.get("recording_url")
    recording_path = call_row.get("recording_path")
    if not recording_path:
        audio_bytes: Optional[bytes] = None
        if recording_url:
            try:
                audio_bytes = await sarvam.download_recording_url(recording_url)
            except SarvamApiError as exc:
                logger.warning("Recording download from URL failed: %s", exc)
        elif interaction_id and sarvam.org_id and sarvam.workspace_id:
            # Sarvam merges call audio asynchronously after the call ends; retry briefly
            for attempt, delay_s in enumerate((3.0, 6.0, 10.0), start=1):
                try:
                    audio_bytes = await sarvam.get_recording_bytes(interaction_id)
                    if audio_bytes:
                        break
                except SarvamApiError as exc:
                    logger.warning(
                        "Analytics recording fetch attempt %d/3 failed for %s: %s",
                        attempt,
                        interaction_id,
                        exc,
                    )
                    if attempt < 3:
                        await asyncio.sleep(delay_s)

        if audio_bytes:
            safe_ext = "mp3" if (recording_url and ".mp3" in recording_url.lower()) else "wav"
            target_path = f"{call_row.get('batch_id') or 'misc'}/{call_id}.{safe_ext}"
            content_type = "audio/mpeg" if safe_ext == "mp3" else "audio/wav"
            try:
                recording_path = await sb.upload_bytes(
                    recordings_bucket, target_path, audio_bytes, content_type=content_type
                )
            except SupabaseError as exc:
                logger.error("Failed uploading recording to Supabase bucket: %s", exc)

    update_payload: Dict[str, Any] = {
        "status": final_call_status,
        "outcome": outcome,
        "outcome_note": outcome_note[:500] if outcome_note else None,
        "callback_at": callback_at,
        "ended_at": datetime.now(timezone.utc).isoformat(),
        "duration_seconds": duration_seconds,
        "transcript": transcript_text or None,
        "transcript_json": transcript_json,
        "recording_url": recording_url,
        "recording_path": recording_path,
        "error": payload.get("failure_reason"),
    }
    updated = await sb.update("calls", {"id": f"eq.{call_id}"}, update_payload)

    # Update lead status and enforce Do Not Call
    if lead_id:
        lead_update: Dict[str, Any] = {"last_outcome": outcome}
        if outcome == "do_not_call":
            lead_update["do_not_call"] = True
        await sb.update("leads", {"id": f"eq.{lead_id}"}, lead_update)

        if outcome == "do_not_call":
            leads = await sb.select("leads", columns="phone", filters={"id": f"eq.{lead_id}"}, limit=1)
            if leads and leads[0].get("phone"):
                await sb.insert(
                    "do_not_call",
                    {
                        "phone": leads[0]["phone"],
                        "reason": outcome_note or "Requested during AI call",
                        "added_by": call_row.get("owner_id"),
                    },
                    upsert=True,
                    on_conflict="phone",
                )

    return updated[0] if updated else call_row


async def sync_call_recording_from_sarvam(
    call_row: Dict[str, Any],
    sb: SupabaseClient,
    sarvam: SarvamClient,
    recordings_bucket: str,
) -> Dict[str, Any]:
    """Backfill a missing recording (and transcript) for a completed call from Sarvam Analytics."""
    if call_row.get("recording_path"):
        return call_row
    attempt_id = call_row.get("provider_call_id")
    if not attempt_id or not sarvam.is_configured():
        return call_row

    interaction = await sarvam.find_interaction_by_attempt(
        attempt_id=attempt_id,
        around_iso=call_row.get("created_at"),
    )
    if not interaction:
        return call_row

    interaction_id = interaction.get("interaction_id")
    if not interaction_id:
        return call_row

    updates: Dict[str, Any] = {}
    try:
        audio_bytes = await sarvam.get_recording_bytes(interaction_id)
        if audio_bytes:
            target_path = f"{call_row.get('batch_id') or 'misc'}/{call_row['id']}.wav"
            recording_path = await sb.upload_bytes(
                recordings_bucket, target_path, audio_bytes, content_type="audio/wav"
            )
            updates["recording_path"] = recording_path
    except (SarvamApiError, SupabaseError) as exc:
        logger.warning("On-demand recording sync failed for call=%s: %s", call_row["id"], exc)

    if not call_row.get("transcript"):
        try:
            tx_resp = await sarvam.get_transcript(interaction_id)
            tx_text, tx_json = format_transcript(tx_resp.get("messages"))
            if tx_text:
                updates["transcript"] = tx_text
                updates["transcript_json"] = tx_json
        except SarvamApiError:
            pass

    if updates:
        updated = await sb.update("calls", {"id": f"eq.{call_row['id']}"}, updates)
        if updated:
            return updated[0]
    return call_row

