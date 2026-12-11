"""Tests for strict per-employee data isolation, admin employee activity view, WhatsApp isolation, and recording streaming."""

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.services.login_otp import SESSION_COOKIE_NAME, issue_session_token
from app.services.sarvam_client import SarvamClient


class RecordingSarvam:
    org_id = "org-1"
    workspace_id = "ws-1"

    def is_configured(self):
        return True

    async def find_interaction_by_attempt(self, attempt_id: str, around_iso=None):
        return {"interaction_id": "20261211/rec-int-1"}

    async def get_recording_bytes(self, interaction_id: str) -> bytes:
        return b"RIFF0123456789WAVDATA"

    async def get_transcript(self, interaction_id: str):
        return {"messages": []}


class MultiUserFakeWhatsApp:
    def __init__(self):
        self.calls = []

    async def get_status(self, user_id: str):
        self.calls.append(("status", user_id))
        return {"user_id": user_id, "status": "connected" if user_id == "u-admin" else "qr_ready", "ready": user_id == "u-admin"}

    async def get_qr(self, user_id: str):
        self.calls.append(("qr", user_id))
        return {"user_id": user_id, "ready": False, "qr_data_url": f"data:image/png;base64,{user_id}"}

    async def send_with_retry(self, phone: str, message: str, user_id=None, max_attempts: int = 3):
        self.calls.append(("send", user_id, phone))
        if user_id != "u-admin":
            return False, 1, "WhatsApp is not connected for this user"
        return True, 1, ""


def _build_client(fake_sb):
    app = create_app()
    cfg = Settings(
        supabase_url="https://example.supabase.co",
        supabase_service_key="test-service-key",
        public_url="https://sanketpatil.duckdns.org",
        sarvam_webhook_secret="test-secret",
        app_secret="unit-test-app-secret-32-bytes-minimum",
    )
    app.state.settings = cfg
    app.state.supabase = fake_sb
    app.state.sarvam = RecordingSarvam()
    app.state.whatsapp = MultiUserFakeWhatsApp()
    return TestClient(app, base_url="https://testserver", raise_server_exceptions=False), cfg


def _cookie_for(cfg: Settings, user_id: str, email: str):
    return {SESSION_COOKIE_NAME: issue_session_token(cfg.app_secret, user_id, email)}


async def _seed_multi_user_data(fake_sb):
    await fake_sb.insert(
        "app_users",
        [
            {"id": "u-admin", "full_name": "Sanket Admin", "role": "admin", "active": True},
            {"id": "u-emp-a", "full_name": "Employee Alpha", "role": "employee", "active": True},
            {"id": "u-emp-b", "full_name": "Employee Beta", "role": "employee", "active": True},
        ],
    )
    await fake_sb.insert(
        "batches",
        [
            {"id": "b-admin", "owner_id": "u-admin", "name": "Admin Batch", "status": "completed", "total_leads": 1},
            {"id": "b-emp-a", "owner_id": "u-emp-a", "name": "Alpha Batch", "status": "completed", "total_leads": 1},
            {"id": "b-emp-b", "owner_id": "u-emp-b", "name": "Beta Batch", "status": "completed", "total_leads": 1},
        ],
    )
    await fake_sb.insert(
        "leads",
        [
            {"id": "l-admin", "batch_id": "b-admin", "owner_id": "u-admin", "name": "Admin Lead", "phone": "+919800000001"},
            {"id": "l-emp-a", "batch_id": "b-emp-a", "owner_id": "u-emp-a", "name": "Alpha Lead", "phone": "+919800000002"},
            {"id": "l-emp-b", "batch_id": "b-emp-b", "owner_id": "u-emp-b", "name": "Beta Lead", "phone": "+919800000003"},
        ],
    )
    await fake_sb.insert(
        "calls",
        [
            {
                "id": "c-admin",
                "batch_id": "b-admin",
                "lead_id": "l-admin",
                "owner_id": "u-admin",
                "status": "completed",
                "outcome": "interested",
                "duration_seconds": 30,
                "provider_call_id": "att-admin",
            },
            {
                "id": "c-emp-a",
                "batch_id": "b-emp-a",
                "lead_id": "l-emp-a",
                "owner_id": "u-emp-a",
                "status": "completed",
                "outcome": "connected",
                "duration_seconds": 22,
                "provider_call_id": "att-emp-a",
            },
            {
                "id": "c-emp-b",
                "batch_id": "b-emp-b",
                "lead_id": "l-emp-b",
                "owner_id": "u-emp-b",
                "status": "completed",
                "outcome": "not_interested",
                "duration_seconds": 15,
                "provider_call_id": "att-emp-b",
            },
        ],
    )
    await fake_sb.insert(
        "followups",
        [
            {"id": "f-admin", "call_id": "c-admin", "lead_id": "l-admin", "channel": "whatsapp", "status": "pending_approval", "body": "Admin msg"},
            {"id": "f-emp-a", "call_id": "c-emp-a", "lead_id": "l-emp-a", "channel": "whatsapp", "status": "pending_approval", "body": "Alpha msg"},
        ],
    )


import pytest


@pytest.mark.asyncio
async def test_employee_data_strictly_isolated_from_other_employees_and_admin(fake_sb):
    await _seed_multi_user_data(fake_sb)
    client, cfg = _build_client(fake_sb)

    emp_a_cookies = _cookie_for(cfg, "u-emp-a", "alpha@zodiac.in")
    emp_b_cookies = _cookie_for(cfg, "u-emp-b", "beta@zodiac.in")
    admin_cookies = _cookie_for(cfg, "u-admin", "admin@zodiac.in")

    # Employee A only sees their own history, batches, master leads, followups
    hist_a = client.get("/api/history", cookies=emp_a_cookies).json()
    assert hist_a["overall_count"] == 1
    assert hist_a["items"][0]["id"] == "c-emp-a"

    # Even if Employee A passes ?owner_id=u-admin, backend must ignore it and show only Employee A
    hist_a_spoof = client.get("/api/history?owner_id=u-admin", cookies=emp_a_cookies).json()
    assert hist_a_spoof["overall_count"] == 1
    assert hist_a_spoof["items"][0]["id"] == "c-emp-a"

    assert [b["id"] for b in client.get("/api/batches", cookies=emp_a_cookies).json()["batches"]] == ["b-emp-a"]
    assert [ld["id"] for ld in client.get("/api/master-leads", cookies=emp_a_cookies).json()["leads"]] == ["l-emp-a"]
    assert [f["id"] for f in client.get("/api/followups", cookies=emp_a_cookies).json()["followups"]] == ["f-emp-a"]

    # Employee A cannot access Admin or Employee B calls, batches, recordings, or employee-activity
    assert client.get("/api/calls/c-admin", cookies=emp_a_cookies).status_code == 403
    assert client.get("/api/calls/c-emp-b", cookies=emp_a_cookies).status_code == 403
    assert client.get("/api/calls/c-emp-b/recording", cookies=emp_a_cookies).status_code == 403
    assert client.get("/api/batches/b-admin", cookies=emp_a_cookies).status_code == 403
    assert client.post("/api/followups/f-admin/approve", json={}, cookies=emp_a_cookies).status_code == 403
    assert client.get("/api/admin/employee-activity", cookies=emp_a_cookies).status_code == 403
    assert client.get("/api/admin/employee-activity", cookies=emp_b_cookies).status_code == 403

    # Admin sees ALL users' activity & can filter by specific employee
    hist_admin = client.get("/api/history", cookies=admin_cookies).json()
    assert hist_admin["overall_count"] == 3

    hist_admin_b = client.get("/api/history?owner_id=u-emp-b", cookies=admin_cookies).json()
    assert hist_admin_b["overall_count"] == 1
    assert hist_admin_b["items"][0]["id"] == "c-emp-b"

    emp_activity = client.get("/api/admin/employee-activity", cookies=admin_cookies)
    assert emp_activity.status_code == 200
    by_uid = {e["user_id"]: e for e in emp_activity.json()["employees"]}
    assert by_uid["u-emp-a"]["calls_total"] == 1
    assert by_uid["u-emp-a"]["connected"] == 1
    assert by_uid["u-emp-b"]["not_interested"] == 1
    assert by_uid["u-admin"]["interested"] == 1


@pytest.mark.asyncio
async def test_whatsapp_session_is_isolated_per_user(fake_sb):
    await _seed_multi_user_data(fake_sb)
    client, cfg = _build_client(fake_sb)

    admin_cookies = _cookie_for(cfg, "u-admin", "admin@zodiac.in")
    emp_a_cookies = _cookie_for(cfg, "u-emp-a", "alpha@zodiac.in")

    st_admin = client.get("/api/whatsapp/status", cookies=admin_cookies).json()
    st_emp = client.get("/api/whatsapp/status", cookies=emp_a_cookies).json()
    assert st_admin["ready"] is True
    assert st_emp["ready"] is False
    assert st_emp["user_id"] == "u-emp-a"

    # Employee A cannot send via Admin's WhatsApp session
    send_emp = client.post(
        "/api/whatsapp/test-send",
        json={"phone": "+919876543210", "message": "Hi"},
        cookies=emp_a_cookies,
    )
    assert send_emp.status_code == 502


@pytest.mark.asyncio
async def test_recording_auto_sync_storage_and_range_streaming(fake_sb):
    await _seed_multi_user_data(fake_sb)
    client, cfg = _build_client(fake_sb)
    emp_a_cookies = _cookie_for(cfg, "u-emp-a", "alpha@zodiac.in")

    # Opening call profile auto-fetches from Sarvam, stores in Supabase, and provides stream_recording_url
    profile = client.get("/api/calls/c-emp-a", cookies=emp_a_cookies)
    assert profile.status_code == 200
    body = profile.json()
    assert body["stream_recording_url"] == "/api/calls/c-emp-a/recording"
    assert "recordings/b-emp-a/c-emp-a.wav" in fake_sb.uploaded_files

    # Full stream 200
    stream_full = client.get("/api/calls/c-emp-a/recording", cookies=emp_a_cookies)
    assert stream_full.status_code == 200
    assert stream_full.content == b"RIFF0123456789WAVDATA"

    # Byte-range stream 206 for audio scrubbing
    stream_range = client.get(
        "/api/calls/c-emp-a/recording",
        headers={"Range": "bytes=0-3"},
        cookies=emp_a_cookies,
    )
    assert stream_range.status_code == 206
    assert stream_range.content == b"RIFF"
    assert stream_range.headers["content-range"].startswith("bytes 0-3/")

