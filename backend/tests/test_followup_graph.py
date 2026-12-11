"""Tests for LangGraph post-call follow-up flow (approval vs auto mode & DNC guard)."""

import pytest

from app.config import Settings
from app.services.followup_graph import build_followup_graph, execute_followup_record
from app.services.mailer import build_email_message


class FakeWhatsApp:
    def __init__(self):
        self.sent = []

    async def send_with_retry(self, phone: str, message: str, user_id=None, max_attempts: int = 3):
        self.sent.append((user_id, phone, message))
        return True, 1, ""


@pytest.mark.asyncio
async def test_langgraph_approval_mode_parks_drafts(fake_sb):
    await fake_sb.insert(
        "leads",
        {
            "id": "lead-10",
            "owner_id": "emp-owner-1",
            "name": "Neha Kapoor",
            "phone": "+919876500001",
            "email": "neha@corp.in",
            "company": "Corp Ltd",
            "do_not_call": False,
        },
    )
    await fake_sb.insert(
        "calls",
        {
            "id": "call-10",
            "lead_id": "lead-10",
            "owner_id": "emp-owner-1",
            "status": "completed",
            "outcome": "interested",
            "transcript": "Agent: Hi Neha\nLead: Yes, please email me details.",
        },
    )
    await fake_sb.insert(
        "message_templates",
        {
            "id": "tpl-1",
            "outcome": "interested",
            "channel": "email",
            "subject": "Hello {{name}}",
            "body": "Body for {{company}}",
            "active": True,
        },
    )

    wa = FakeWhatsApp()
    settings = Settings(llm_api_key="")
    graph = build_followup_graph(fake_sb, settings, wa)
    out = await graph.ainvoke({"call_id": "call-10"})

    assert len(out["results"]) == 2
    assert all(r["status"] == "pending_approval" for r in fake_sb.tables["followups"])
    assert len(wa.sent) == 0

    # Approve WhatsApp followup explicitly
    wa_row = next(r for r in fake_sb.tables["followups"] if r["channel"] == "whatsapp")
    approved = await execute_followup_record(wa_row["id"], fake_sb, settings, wa)
    assert approved["status"] == "sent"
    assert len(wa.sent) == 1
    assert wa.sent[0][0] == "emp-owner-1"


@pytest.mark.asyncio
async def test_langgraph_skips_dnc_leads(fake_sb):
    await fake_sb.insert(
        "leads",
        {
            "id": "lead-dnc",
            "name": "Blocked Lead",
            "phone": "+919876500099",
            "email": "blocked@corp.in",
            "do_not_call": True,
        },
    )
    await fake_sb.insert(
        "calls",
        {
            "id": "call-dnc",
            "lead_id": "lead-dnc",
            "status": "completed",
            "outcome": "do_not_call",
            "transcript": "Lead: Stop calling me.",
        },
    )

    wa = FakeWhatsApp()
    graph = build_followup_graph(fake_sb, Settings(llm_api_key=""), wa)
    out = await graph.ainvoke({"call_id": "call-dnc"})
    assert out["results"] == []
    assert len(fake_sb.tables["followups"]) == 0
    assert len(wa.sent) == 0


def test_build_email_message_headers_and_multipart():
    msg = build_email_message(
        sender="ai.sanketpatil007@gmail.com",
        to_email="lead@company.in",
        subject="Following up from Zodiac HR Consultants",
        body="Hi Priya,\n\nGreat speaking with you today.",
    )
    assert "Zodiac HR Consultants" in msg["From"]
    assert msg["Message-ID"].endswith("@gmail.com>")
    assert msg["Date"]
    assert msg["Reply-To"] == "ai.sanketpatil007@gmail.com"
    assert msg.is_multipart()

