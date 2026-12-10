"""Sarvam Voice Agents (Samvaad) API client verified against docs.sarvam.ai.

Verified endpoints:
- Instant Outbound Create:
  POST https://apps.sarvam.ai/api/outbounds/v1/orgs/{org_id}/workspaces/{workspace_id}/outbounds
- Analytics Get Transcript:
  GET https://apps.sarvam.ai/api/analytics/v1/{org_id}/{workspace_id}/{app_id}/transcripts/{interaction_id}
- Analytics Get Recording:
  GET https://apps.sarvam.ai/api/analytics/v1/{org_id}/{workspace_id}/{app_id}/recordings/{interaction_id}
- Analytics List Interactions:
  GET https://apps.sarvam.ai/api/analytics/v1/{org_id}/{workspace_id}/{app_id}/interactions
Auth header: X-API-Key
"""

import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional
from urllib.parse import quote
import httpx

from app.config import Settings

logger = logging.getLogger(__name__)


class SarvamApiError(RuntimeError):
    """Raised when a Sarvam Voice Agents API call fails."""

    def __init__(self, status_code: int, detail: str):
        self.status_code = status_code
        super().__init__(f"Sarvam API error {status_code}: {detail}")


def _clean_lead_field(val: Any) -> str:
    if val is None:
        return ""
    text = str(val).strip()
    if not text or text.lower() in {"none", "null", "nan", "n/a", "-", "--", "—"}:
        return ""
    return text


def build_safe_agent_variables(lead: Dict[str, Any]) -> Dict[str, str]:
    """Build Sarvam agent_variables with safe defaults so the agent never reads 'None'."""
    raw_summary = _clean_lead_field(lead.get("summary")) or "a brief introduction to our hiring solutions"
    short_summary = raw_summary[:240].strip()

    return {
        "name": _clean_lead_field(lead.get("name")) or "there",
        "company": _clean_lead_field(lead.get("company")) or "your organisation",
        "position": _clean_lead_field(lead.get("position")) or "talent acquisition",
        "location": _clean_lead_field(lead.get("location")) or "India",
        "summary": short_summary,
    }


def build_initial_bot_message(
    lead: Dict[str, Any],
    agent_name: str = "Aarav",
    company_name: str = "Zodiac HR Consultants",
) -> str:
    """Build a crisp spoken greeting with real lead fields so Turn 1 never has blanks."""
    name = _clean_lead_field(lead.get("name"))
    company = _clean_lead_field(lead.get("company"))
    speaker = _clean_lead_field(agent_name) or "Aarav"
    org = _clean_lead_field(company_name) or "Zodiac HR Consultants"

    if name and company:
        return f"Hello, this is {speaker} calling from {org}. Am I speaking with {name} from {company}?"
    if name:
        return f"Hello, this is {speaker} calling from {org}. Am I speaking with {name}?"
    if company:
        return f"Hello, this is {speaker} calling from {org}. Am I speaking with the hiring team at {company}?"
    return f"Hello, this is {speaker} calling from {org}. Am I speaking with the hiring team?"


class SarvamClient:
    """Async HTTP client for Sarvam Instant Outbound and Analytics APIs."""

    BASE_OUTBOUND = "https://apps.sarvam.ai/api/outbounds/v1"
    BASE_ANALYTICS = "https://apps.sarvam.ai/api/analytics/v1"

    def __init__(self, settings: Settings):
        self.api_key = settings.sarvam_api_key
        self.org_id = settings.sarvam_org_id
        self.workspace_id = settings.sarvam_workspace_id
        self.agent_id = settings.sarvam_agent_id
        self.app_version = settings.sarvam_app_version
        self.connection_id = settings.sarvam_connection_id
        self.from_number = settings.sarvam_from_number
        self.public_url = settings.public_url.rstrip("/")
        self.webhook_secret = settings.sarvam_webhook_secret
        self._http = httpx.AsyncClient(timeout=30.0)

    async def close(self) -> None:
        await self._http.aclose()

    def _headers(self) -> Dict[str, str]:
        return {
            "X-API-Key": self.api_key,
            "Content-Type": "application/json",
        }

    async def _request_with_backoff(
        self,
        method: str,
        url: str,
        **kwargs: Any,
    ) -> httpx.Response:
        """Execute HTTP request honoring Retry-After on HTTP 429."""
        delay = 2.0
        for attempt in range(4):
            resp = await self._http.request(method, url, headers=self._headers(), **kwargs)
            if resp.status_code == 429 and attempt < 3:
                retry_after = resp.headers.get("Retry-After")
                wait_s = float(retry_after) if retry_after and retry_after.isdigit() else delay
                logger.warning("Sarvam rate limit hit, waiting %.1fs", wait_s)
                await asyncio.sleep(min(wait_s, 30.0))
                delay *= 2
                continue
            return resp
        return resp  # pragma: no cover

    def is_configured(self) -> bool:
        """Check whether required Sarvam identifiers are populated."""
        return bool(
            self.api_key
            and self.org_id
            and self.workspace_id
            and self.agent_id
            and self.connection_id
            and self.from_number
        )

    async def create_outbound_call(
        self,
        to_phone: str,
        agent_variables: Dict[str, str],
        metadata: Optional[Dict[str, Any]] = None,
        initial_bot_message: Optional[str] = None,
        app_version: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Trigger a single outbound call via Sarvam Instant Outbound API."""
        if not self.is_configured():
            missing = [
                k
                for k, v in {
                    "SARVAM_API_KEY": self.api_key,
                    "SARVAM_ORG_ID": self.org_id,
                    "SARVAM_WORKSPACE_ID": self.workspace_id,
                    "SARVAM_AGENT_ID": self.agent_id,
                    "SARVAM_CONNECTION_ID": self.connection_id,
                    "SARVAM_FROM_NUMBER": self.from_number,
                }.items()
                if not v
            ]
            raise SarvamApiError(400, f"Sarvam configuration incomplete. Missing: {', '.join(missing)}")

        url = f"{self.BASE_OUTBOUND}/orgs/{self.org_id}/workspaces/{self.workspace_id}/outbounds"
        webhook_url = f"{self.public_url}/api/sarvam/webhook"
        if self.webhook_secret:
            webhook_url = f"{webhook_url}?secret={quote(self.webhook_secret, safe='')}"

        app_config: Dict[str, Any] = {
            "app_id": self.agent_id,
            "app_version": app_version or self.app_version,
            "connection_config": {
                "connection_id": self.connection_id,
                "agent_phone_number": self.from_number,
            },
            "agent_variables": agent_variables,
        }
        if initial_bot_message:
            app_config["app_overrides"] = {"initial_bot_message": initial_bot_message}

        payload: Dict[str, Any] = {
            "app_config": app_config,
            "user_config": {
                "user_phone_number": to_phone,
            },
            "webhook_config": {
                "url": webhook_url,
                "metadata": metadata or {},
            },
        }
        resp = await self._request_with_backoff("POST", url, json=payload)
        if resp.status_code >= 400:
            raise SarvamApiError(resp.status_code, resp.text)
        return resp.json()

    async def get_transcript(self, interaction_id: str) -> Dict[str, Any]:
        """Fetch turn-by-turn transcript from Sarvam Analytics API."""
        encoded_id = quote(interaction_id, safe="")
        url = (
            f"{self.BASE_ANALYTICS}/{self.org_id}/{self.workspace_id}/"
            f"{self.agent_id}/transcripts/{encoded_id}"
        )
        resp = await self._request_with_backoff("GET", url)
        if resp.status_code >= 400:
            raise SarvamApiError(resp.status_code, resp.text)
        return resp.json()

    async def get_recording_bytes(self, interaction_id: str) -> bytes:
        """Download WAV recording bytes from Sarvam Analytics API."""
        encoded_id = quote(interaction_id, safe="")
        url = (
            f"{self.BASE_ANALYTICS}/{self.org_id}/{self.workspace_id}/"
            f"{self.agent_id}/recordings/{encoded_id}"
        )
        resp = await self._request_with_backoff("GET", url)
        if resp.status_code >= 400:
            raise SarvamApiError(resp.status_code, resp.text)
        return resp.content

    async def download_recording_url(self, url: str) -> bytes:
        """Download recording directly from a provided URL."""
        resp = await self._http.get(url, timeout=45.0)
        if resp.status_code >= 400:
            raise SarvamApiError(resp.status_code, f"Failed downloading recording: {resp.status_code}")
        return resp.content

    async def find_interaction_by_attempt(
        self,
        attempt_id: str,
        around_iso: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """Look up an interaction in Sarvam Analytics matching attempt_id / job_id."""
        if not attempt_id or not self.org_id or not self.workspace_id or not self.agent_id:
            return None

        try:
            anchor = (
                datetime.fromisoformat(around_iso.replace("Z", "+00:00"))
                if around_iso
                else datetime.now(timezone.utc)
            )
        except ValueError:
            anchor = datetime.now(timezone.utc)

        start_dt = (anchor - timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
        end_dt = (datetime.now(timezone.utc) + timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
        url = f"{self.BASE_ANALYTICS}/{self.org_id}/{self.workspace_id}/{self.agent_id}/interactions"

        for field_name in ("job_id", "attempt_id"):
            filters = json.dumps([{"field": field_name, "operator": "equals", "value": attempt_id}])
            resp = await self._request_with_backoff(
                "GET",
                url,
                params={
                    "start_datetime": start_dt,
                    "end_datetime": end_dt,
                    "limit": 5,
                    "filter_conditions": filters,
                },
            )
            if resp.status_code < 400:
                items = resp.json().get("items") or []
                if items:
                    return items[0]
        return None

