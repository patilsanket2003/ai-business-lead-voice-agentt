"""Tests for Sarvam agent variables, webhook security, outcome mapping, and DNC enforcement."""

import hashlib
import hmac
import time
import pytest

from app.services.call_queue import BatchCallQueueManager
from app.services.call_results import (
    ALLOWED_OUTCOMES,
    map_call_outcome,
    process_sarvam_result,
    sync_call_recording_from_sarvam,
    verify_sarvam_webhook,
)
from app.services.sarvam_client import build_initial_bot_message, build_safe_agent_variables


class FakeSarvam:
    org_id = "org-1"
    workspace_id = "ws-1"

    def is_configured(self):
        return True

    async def get_transcript(self, interaction_id: str):
        return {"messages": []}

    async def get_recording_bytes(self, interaction_id: str) -> bytes:
        return b"RIFFfakewavdata"

    async def download_recording_url(self, url: str) -> bytes:
        return b"RIFFfakewavdata"

    async def find_interaction_by_attempt(self, attempt_id: str, around_iso=None):
        return {"interaction_id": "20261210/test-interaction"}


def test_safe_agent_variables_never_say_none():
    vars_dict = build_safe_agent_variables(
        {"name": None, "company": "None", "position": "", "location": "N/A", "summary": None}
    )
    for k, v in vars_dict.items():
        assert v != ""
        assert "none" not in v.lower()
        assert v != "N/A"


def test_initial_bot_message_handles_full_and_missing_fields():
    full = build_initial_bot_message(
        {"name": "Sanket Patil", "company": "Sunrise Textiles"},
        agent_name="Aarav",
        company_name="Zodiac HR Consultants",
    )
    assert "Sanket Patil from Sunrise Textiles" in full

    missing = build_initial_bot_message(
        {"name": None, "company": "N/A"},
        agent_name="Aarav",
        company_name="Zodiac HR Consultants",
    )
    assert "with  from" not in missing
    assert "hiring team" in missing


def test_verify_sarvam_hmac_signature():
    secret = "whsec_test_123"
    body = b'{"attempt_id":"att-1","status":"connected"}'
    ts = str(int(time.time()))
    sig = hmac.new(secret.encode(), f"{ts}.".encode() + body, hashlib.sha256).hexdigest()

    assert verify_sarvam_webhook(secret, body, f"sha256={sig}", ts, None, None) is True
    assert verify_sarvam_webhook(secret, body, "sha256=bad", ts, None, None) is False
    assert verify_sarvam_webhook(secret, body, None, None, "whsec_test_123", None) is True
    assert verify_sarvam_webhook(secret, body, None, None, None, None) is False


def test_map_call_outcome_all_categories():
    out_dnc, _ = map_call_outcome(
        {"status": "connected", "final_agent_variables": {"call_disposition": "dnd_request"}},
        "Please do not call me again",
    )
    assert out_dnc == "do_not_call"

    out_cb, _ = map_call_outcome(
        {"status": "connected", "final_agent_variables": {"callback_time": "2026-12-10T15:00:00+05:30"}},
        "Call me tomorrow at 3 PM",
    )
    assert out_cb == "callback_scheduled"

    out_int, _ = map_call_outcome(
        {"status": "connected", "final_agent_variables": {"call_disposition": "interested"}},
        "Sure send me profiles",
    )
    assert out_int == "interested"

    out_nc, _ = map_call_outcome({"status": "no_answer"}, "")
    assert out_nc == "not_connected"

    out_tg, _ = map_call_outcome({"status": "failed", "failure_reason": "SIP 503"}, "")
    assert out_tg == "technical_glitch"

    for o in (out_dnc, out_cb, out_int, out_nc, out_tg):
        assert o in ALLOWED_OUTCOMES


@pytest.mark.asyncio
async def test_process_sarvam_result_uploads_recording_and_adds_dnc(fake_sb):
    await fake_sb.insert(
        "leads",
        {"id": "lead-1", "batch_id": "batch-1", "name": "Rohan", "phone": "+919876543210", "do_not_call": False},
    )
    await fake_sb.insert(
        "calls",
        {"id": "call-1", "lead_id": "lead-1", "batch_id": "batch-1", "provider_call_id": "att-99", "status": "in_progress"},
    )

    payload = {
        "attempt_id": "att-99",
        "status": "connected",
        "duration": 25.4,
        "interaction_id": "20261209/abc",
        "final_agent_variables": {"call_disposition": "dnd_request"},
        "interaction_transcript": [
            {"role": "agent", "en_text": "Hello Rohan"},
            {"role": "user", "en_text": "Please do not call again."},
        ],
    }
    updated = await process_sarvam_result(payload, fake_sb, FakeSarvam(), "recordings")
    assert updated["outcome"] == "do_not_call"
    assert updated["recording_path"] == "batch-1/call-1.wav"
    assert "recordings/batch-1/call-1.wav" in fake_sb.uploaded_files
    assert fake_sb.tables["leads"][0]["do_not_call"] is True
    assert fake_sb.tables["do_not_call"][0]["phone"] == "+919876543210"


@pytest.mark.asyncio
async def test_call_queue_dnc_and_limits(fake_sb):
    queue = BatchCallQueueManager(fake_sb, FakeSarvam())
    assert await queue._is_dnc({"phone": "+919876543210", "do_not_call": True}) is True
    await fake_sb.insert("do_not_call", {"phone": "+919999988888", "reason": "opt out"})
    assert await queue._is_dnc({"phone": "9999988888", "do_not_call": False}) is True
    assert await queue._is_dnc({"phone": "9123456789", "do_not_call": False}) is False

    max_c, cap = await queue._load_limits()
    assert max_c == 4
    assert cap == 100


@pytest.mark.asyncio
async def test_sync_call_recording_from_sarvam(fake_sb):
    created = await fake_sb.insert(
        "calls",
        {"id": "call-sync-1", "batch_id": "b-1", "provider_call_id": "att-sync", "status": "completed"},
    )
    updated = await sync_call_recording_from_sarvam(created[0], fake_sb, FakeSarvam(), "recordings")
    assert updated["recording_path"] == "b-1/call-sync-1.wav"
    assert "recordings/b-1/call-sync-1.wav" in fake_sb.uploaded_files

