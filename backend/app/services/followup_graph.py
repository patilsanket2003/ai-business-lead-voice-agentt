"""LangGraph post-call follow-up workflow.

Nodes:
1. load_call_and_lead: Fetch call, lead, settings, DNC check, and active message_templates.
2. classify_outcome: Confirm/refine outcome from transcript & LLM (never overriding DNC).
3. extract_details: Extract callback_time, objection, and preferred language from transcript.
4. draft_messages: Render email & WhatsApp drafts from message_templates (personalized via LLM or safe template fill).
5. route_mode: Branch on settings.followup_mode ('auto' vs 'approval').
6. persist_pending_approval / send_followups: Save to followups table and send with 3x retry.
"""

import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Literal, Optional, TypedDict

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from langgraph.graph import END, StateGraph

from app.config import Settings
from app.services.call_results import ALLOWED_OUTCOMES
from app.services.mailer import send_email_with_retry
from app.services.whatsapp_client import WhatsAppClient
from app.supabase_client import SupabaseClient

logger = logging.getLogger(__name__)


class FollowupState(TypedDict, total=False):
    call_id: str
    call: Dict[str, Any]
    lead: Dict[str, Any]
    blocked_dnc: bool
    outcome: str
    language: str
    callback_time: str
    objection: str
    followup_mode: str
    templates: List[Dict[str, Any]]
    email_subject: str
    email_body: str
    whatsapp_body: str
    results: List[Dict[str, Any]]


def _build_llm(settings: Settings) -> Optional[ChatOpenAI]:
    if not settings.llm_api_key:
        return None
    return ChatOpenAI(
        api_key=settings.llm_api_key,
        base_url=settings.openai_base_url,
        model=settings.openai_model,
        temperature=0.2,
        timeout=25,
    )


def _render_template(template_text: str, lead: Dict[str, Any], details: Dict[str, str]) -> str:
    """Safely fill template placeholders without raising KeyError on unknown tokens."""
    company_name = details.get("company_name") or "Zodiac HR Consultants"
    replacements = {
        "{{name}}": lead.get("name") or "there",
        "{name}": lead.get("name") or "there",
        "{{company}}": lead.get("company") or "your team",
        "{company}": lead.get("company") or "your team",
        "{{position}}": lead.get("position") or "your open roles",
        "{position}": lead.get("position") or "your open roles",
        "{{location}}": lead.get("location") or "",
        "{location}": lead.get("location") or "",
        "{{callback_time}}": details.get("callback_time") or "",
        "{callback_time}": details.get("callback_time") or "",
        "{{company_name}}": company_name,
        "{company_name}": company_name,
    }
    rendered = template_text
    for token, value in replacements.items():
        rendered = rendered.replace(token, value)
    return rendered.strip()


def build_followup_graph(
    sb: SupabaseClient,
    settings: Settings,
    wa_client: WhatsAppClient,
):
    """Compile the LangGraph post-call follow-up StateGraph."""
    llm = _build_llm(settings)

    async def load_call_and_lead(state: FollowupState) -> FollowupState:
        call_id = state["call_id"]
        calls = await sb.select("calls", filters={"id": f"eq.{call_id}"}, limit=1)
        if not calls:
            return {"blocked_dnc": True}
        call = calls[0]

        lead: Dict[str, Any] = {}
        if call.get("lead_id"):
            leads = await sb.select("leads", filters={"id": f"eq.{call['lead_id']}"}, limit=1)
            if leads:
                lead = leads[0]

        # Enforce Do Not Call rule strictly
        is_dnc = bool(lead.get("do_not_call")) or call.get("outcome") == "do_not_call"
        if not is_dnc and lead.get("phone"):
            dnc_rows = await sb.select(
                "do_not_call", columns="phone", filters={"phone": f"eq.{lead['phone']}"}, limit=1
            )
            is_dnc = len(dnc_rows) > 0

        settings_rows = await sb.select("settings", columns="key,value")
        cfg = {r["key"]: r["value"] for r in settings_rows}
        followup_mode = str(cfg.get("followup_mode") or "approval").lower()
        if followup_mode not in {"auto", "approval"}:
            followup_mode = "approval"

        templates = await sb.select("message_templates", filters={"active": "eq.true"})

        return {
            "call": call,
            "lead": lead,
            "blocked_dnc": is_dnc,
            "outcome": call.get("outcome") or "other",
            "followup_mode": followup_mode,
            "templates": templates,
        }

    async def classify_outcome(state: FollowupState) -> FollowupState:
        if state.get("blocked_dnc"):
            return {"outcome": "do_not_call"}

        call = state.get("call", {})
        current_outcome = state.get("outcome") or "other"
        transcript = (call.get("transcript") or "").strip()

        if not transcript or not llm or current_outcome == "do_not_call":
            return {"outcome": current_outcome}

        try:
            resp = await llm.ainvoke(
                [
                    SystemMessage(
                        content=(
                            "Classify this B2B recruitment call transcript into exactly ONE of: "
                            + ", ".join(ALLOWED_OUTCOMES)
                            + ". Reply with JSON: {\"outcome\": \"...\", \"note\": \"short note\"}."
                        )
                    ),
                    HumanMessage(content=f"Current outcome: {current_outcome}\n\nTranscript:\n{transcript[:4000]}"),
                ]
            )
            raw = str(resp.content).strip()
            start = raw.find("{")
            end = raw.rfind("}") + 1
            if start >= 0 and end > start:
                parsed = json.loads(raw[start:end])
                candidate = str(parsed.get("outcome", "")).strip()
                if candidate in ALLOWED_OUTCOMES:
                    if candidate == "do_not_call":
                        return {"outcome": "do_not_call", "blocked_dnc": True}
                    return {"outcome": candidate}
        except Exception as exc:
            logger.warning("LLM outcome classification fallback to %s: %s", current_outcome, exc)

        return {"outcome": current_outcome}

    async def extract_details(state: FollowupState) -> FollowupState:
        if state.get("blocked_dnc"):
            return {}

        call = state.get("call", {})
        transcript = (call.get("transcript") or "").strip()
        callback_time = str(call.get("callback_at") or "")
        objection = ""
        language = "English"

        if transcript and llm:
            try:
                resp = await llm.ainvoke(
                    [
                        SystemMessage(
                            content=(
                                "Extract from this call transcript as JSON: "
                                '{"language": "English|Hindi|...", "callback_time": "...", "objection": "..."}. '
                                "Leave empty string if not mentioned."
                            )
                        ),
                        HumanMessage(content=transcript[:4000]),
                    ]
                )
                raw = str(resp.content).strip()
                start = raw.find("{")
                end = raw.rfind("}") + 1
                if start >= 0 and end > start:
                    parsed = json.loads(raw[start:end])
                    language = str(parsed.get("language") or "English").strip() or "English"
                    callback_time = str(parsed.get("callback_time") or callback_time).strip()
                    objection = str(parsed.get("objection") or "").strip()
            except Exception as exc:
                logger.warning("LLM detail extraction skipped: %s", exc)

        return {
            "language": language,
            "callback_time": callback_time,
            "objection": objection,
        }

    async def draft_messages(state: FollowupState) -> FollowupState:
        if state.get("blocked_dnc"):
            return {}

        lead = state.get("lead", {})
        outcome = state.get("outcome") or "other"
        language = state.get("language") or "English"
        templates = state.get("templates") or []

        def _pick(channel: str) -> Optional[Dict[str, Any]]:
            for t in templates:
                if t.get("channel") == channel and t.get("outcome") == outcome:
                    return t
            for t in templates:
                if t.get("channel") == channel and t.get("outcome") == "other":
                    return t
            return None

        email_tpl = _pick("email")
        wa_tpl = _pick("whatsapp")

        details = {
            "callback_time": state.get("callback_time", ""),
            "objection": state.get("objection", ""),
            "company_name": "Zodiac HR Consultants",
        }

        default_subject = f"Following up from Zodiac HR Consultants — {lead.get('company') or 'Hiring Support'}"
        default_email_body = (
            f"Hi {lead.get('name') or 'there'},\n\n"
            "Thank you for speaking with our team at Zodiac HR Consultants today.\n"
            "We would love to support your hiring needs whenever convenient.\n\n"
            "Warm regards,\nZodiac HR Consultants"
        )
        default_wa_body = (
            f"Hi {lead.get('name') or 'there'}, thank you for your time with Zodiac HR Consultants today! "
            "Feel free to reply here anytime."
        )

        email_subject = _render_template(
            (email_tpl or {}).get("subject") or default_subject, lead, details
        )
        email_body = _render_template(
            (email_tpl or {}).get("body") or default_email_body, lead, details
        )
        whatsapp_body = _render_template(
            (wa_tpl or {}).get("body") or default_wa_body, lead, details
        )

        # Light LLM adaptation for language/objection while preserving factual accuracy
        transcript = (state.get("call", {}).get("transcript") or "").strip()
        if llm and transcript and language.lower() not in {"english", ""}:
            try:
                resp = await llm.ainvoke(
                    [
                        SystemMessage(
                            content=(
                                f"Adapt these two recruitment follow-up drafts naturally for language={language}. "
                                "Keep them concise, polite, factual (never invent offers or dates), and return JSON: "
                                '{"email_subject": "...", "email_body": "...", "whatsapp_body": "..."}.'
                            )
                        ),
                        HumanMessage(
                            content=json.dumps(
                                {
                                    "email_subject": email_subject,
                                    "email_body": email_body,
                                    "whatsapp_body": whatsapp_body,
                                    "objection": state.get("objection", ""),
                                    "callback_time": state.get("callback_time", ""),
                                }
                            )
                        ),
                    ]
                )
                raw = str(resp.content).strip()
                start = raw.find("{")
                end = raw.rfind("}") + 1
                if start >= 0 and end > start:
                    parsed = json.loads(raw[start:end])
                    email_subject = str(parsed.get("email_subject") or email_subject)
                    email_body = str(parsed.get("email_body") or email_body)
                    whatsapp_body = str(parsed.get("whatsapp_body") or whatsapp_body)
            except Exception as exc:
                logger.warning("LLM message adaptation skipped: %s", exc)

        return {
            "email_subject": email_subject,
            "email_body": email_body,
            "whatsapp_body": whatsapp_body,
        }

    def route_after_draft(state: FollowupState) -> Literal["skip_dnc", "save_pending", "send_now"]:
        if state.get("blocked_dnc"):
            return "skip_dnc"
        if state.get("followup_mode") == "auto":
            return "send_now"
        return "save_pending"

    async def skip_dnc(state: FollowupState) -> FollowupState:
        logger.info("Skipping followups for call=%s (DNC or missing call)", state.get("call_id"))
        return {"results": []}

    async def save_pending(state: FollowupState) -> FollowupState:
        call_id = state["call_id"]
        lead = state.get("lead", {})
        lead_id = lead.get("id")
        now_iso = datetime.now(timezone.utc).isoformat()
        created: List[Dict[str, Any]] = []

        if lead.get("email"):
            rows = await sb.insert(
                "followups",
                {
                    "call_id": call_id,
                    "lead_id": lead_id,
                    "channel": "email",
                    "status": "pending_approval",
                    "subject": state.get("email_subject"),
                    "body": state.get("email_body"),
                    "scheduled_for": now_iso,
                    "attempts": 0,
                },
            )
            created.extend(rows)

        if lead.get("phone"):
            rows = await sb.insert(
                "followups",
                {
                    "call_id": call_id,
                    "lead_id": lead_id,
                    "channel": "whatsapp",
                    "status": "pending_approval",
                    "subject": None,
                    "body": state.get("whatsapp_body"),
                    "scheduled_for": now_iso,
                    "attempts": 0,
                },
            )
            created.extend(rows)

        return {"results": created}

    async def send_now(state: FollowupState) -> FollowupState:
        call_id = state["call_id"]
        lead = state.get("lead", {})
        lead_id = lead.get("id")
        now_iso = datetime.now(timezone.utc).isoformat()
        results: List[Dict[str, Any]] = []

        if lead.get("email"):
            ok, attempts, err = await send_email_with_retry(
                settings,
                lead["email"],
                state.get("email_subject") or "Follow up from Zodiac HR Consultants",
                state.get("email_body") or "",
            )
            rows = await sb.insert(
                "followups",
                {
                    "call_id": call_id,
                    "lead_id": lead_id,
                    "channel": "email",
                    "status": "sent" if ok else "failed",
                    "subject": state.get("email_subject"),
                    "body": state.get("email_body"),
                    "scheduled_for": now_iso,
                    "sent_at": datetime.now(timezone.utc).isoformat() if ok else None,
                    "attempts": attempts,
                    "error": err or None,
                },
            )
            results.extend(rows)

        if lead.get("phone"):
            owner_id = state.get("call", {}).get("owner_id") or lead.get("owner_id")
            ok, attempts, err = await wa_client.send_with_retry(
                lead["phone"], state.get("whatsapp_body") or "", user_id=owner_id
            )
            rows = await sb.insert(
                "followups",
                {
                    "call_id": call_id,
                    "lead_id": lead_id,
                    "channel": "whatsapp",
                    "status": "sent" if ok else "failed",
                    "subject": None,
                    "body": state.get("whatsapp_body"),
                    "scheduled_for": now_iso,
                    "sent_at": datetime.now(timezone.utc).isoformat() if ok else None,
                    "attempts": attempts,
                    "error": err or None,
                },
            )
            results.extend(rows)

        return {"results": results}

    graph = StateGraph(FollowupState)
    graph.add_node("load_call_and_lead", load_call_and_lead)
    graph.add_node("classify_outcome", classify_outcome)
    graph.add_node("extract_details", extract_details)
    graph.add_node("draft_messages", draft_messages)
    graph.add_node("skip_dnc", skip_dnc)
    graph.add_node("save_pending", save_pending)
    graph.add_node("send_now", send_now)

    graph.set_entry_point("load_call_and_lead")
    graph.add_edge("load_call_and_lead", "classify_outcome")
    graph.add_edge("classify_outcome", "extract_details")
    graph.add_edge("extract_details", "draft_messages")
    graph.add_conditional_edges(
        "draft_messages",
        route_after_draft,
        {
            "skip_dnc": "skip_dnc",
            "save_pending": "save_pending",
            "send_now": "send_now",
        },
    )
    graph.add_edge("skip_dnc", END)
    graph.add_edge("save_pending", END)
    graph.add_edge("send_now", END)

    return graph.compile()


async def execute_followup_record(
    followup_id: str,
    sb: SupabaseClient,
    settings: Settings,
    wa_client: WhatsAppClient,
    override_subject: Optional[str] = None,
    override_body: Optional[str] = None,
) -> Dict[str, Any]:
    """Approve/retry an existing followup row, enforcing DNC before sending."""
    rows = await sb.select("followups", filters={"id": f"eq.{followup_id}"}, limit=1)
    if not rows:
        raise ValueError("Follow-up record not found")
    item = rows[0]

    leads = await sb.select("leads", filters={"id": f"eq.{item['lead_id']}"}, limit=1)
    if not leads:
        raise ValueError("Lead not found for follow-up")
    lead = leads[0]

    # Strict DNC enforcement
    if lead.get("do_not_call"):
        updated = await sb.update(
            "followups",
            {"id": f"eq.{followup_id}"},
            {"status": "cancelled", "error": "Blocked: lead is marked Do Not Call"},
        )
        return updated[0]
    if lead.get("phone"):
        dnc = await sb.select("do_not_call", filters={"phone": f"eq.{lead['phone']}"}, limit=1)
        if dnc:
            updated = await sb.update(
                "followups",
                {"id": f"eq.{followup_id}"},
                {"status": "cancelled", "error": "Blocked: phone is in do_not_call"},
            )
            return updated[0]

    subject = override_subject if override_subject is not None else (item.get("subject") or "")
    body = override_body if override_body is not None else (item.get("body") or "")

    if item["channel"] == "email":
        ok, attempts, err = await send_email_with_retry(settings, lead.get("email") or "", subject, body)
    else:
        owner_id = lead.get("owner_id")
        if not owner_id and item.get("call_id"):
            crows = await sb.select("calls", columns="owner_id", filters={"id": f"eq.{item['call_id']}"}, limit=1)
            if crows:
                owner_id = crows[0].get("owner_id")
        ok, attempts, err = await wa_client.send_with_retry(
            lead.get("phone") or "", body, user_id=owner_id
        )

    total_attempts = int(item.get("attempts") or 0) + attempts
    updated = await sb.update(
        "followups",
        {"id": f"eq.{followup_id}"},
        {
            "subject": subject or None,
            "body": body,
            "status": "sent" if ok else "failed",
            "sent_at": datetime.now(timezone.utc).isoformat() if ok else None,
            "attempts": total_attempts,
            "error": err or None,
        },
    )
    return updated[0]

