"""Internal HTTP client for the per-user isolated WhatsApp Web service container."""

import asyncio
import logging
from typing import Any, Dict, Optional, Tuple
import httpx

from app.config import Settings

logger = logging.getLogger(__name__)


class WhatsAppClient:
    """Async client calling internal http://whatsapp:4000 endpoints scoped by user_id."""

    def __init__(self, settings: Settings):
        self.base_url = settings.whatsapp_service_url.rstrip("/")
        self._http = httpx.AsyncClient(timeout=30.0)

    async def close(self) -> None:
        await self._http.aclose()

    async def get_status(self, user_id: str) -> Dict[str, Any]:
        try:
            resp = await self._http.get(
                f"{self.base_url}/status", params={"user_id": user_id}
            )
            resp.raise_for_status()
            return resp.json()
        except Exception as exc:
            return {"status": "unreachable", "ready": False, "error": str(exc)}

    async def get_qr(self, user_id: str) -> Dict[str, Any]:
        try:
            resp = await self._http.get(
                f"{self.base_url}/qr", params={"user_id": user_id}
            )
            resp.raise_for_status()
            return resp.json()
        except Exception as exc:
            return {"ready": False, "qr_data_url": None, "error": str(exc)}

    async def request_pairing_code(self, user_id: str, phone: str) -> Dict[str, Any]:
        resp = await self._http.post(
            f"{self.base_url}/pairing-code", json={"user_id": user_id, "phone": phone}
        )
        data = resp.json()
        if resp.status_code >= 400:
            raise RuntimeError(data.get("error") or f"HTTP {resp.status_code}")
        return data

    async def reset_session(self, user_id: str) -> Dict[str, Any]:
        resp = await self._http.post(
            f"{self.base_url}/reset", json={"user_id": user_id}
        )
        resp.raise_for_status()
        return resp.json()

    async def send_with_retry(
        self,
        phone: str,
        message: str,
        user_id: Optional[str] = None,
        max_attempts: int = 3,
    ) -> Tuple[bool, int, str]:
        """Send WhatsApp message via the lead owner's WhatsApp session with up to 3 attempts."""
        if not phone:
            return False, 1, "Lead has no phone number"
        if not user_id:
            return False, 1, "Missing owner user_id for isolated WhatsApp session"

        last_error = ""
        for attempt in range(1, max_attempts + 1):
            try:
                resp = await self._http.post(
                    f"{self.base_url}/send",
                    json={"user_id": user_id, "phone": phone, "message": message},
                )
                if resp.status_code < 400:
                    data = resp.json()
                    if data.get("success"):
                        return True, attempt, ""
                    last_error = str(data.get("error") or "Unknown WhatsApp send error")
                else:
                    last_error = f"HTTP {resp.status_code}: {resp.text[:300]}"
            except Exception as exc:
                last_error = str(exc)

            logger.warning(
                "WhatsApp send attempt %d/%d failed for user=%s: %s",
                attempt,
                max_attempts,
                user_id,
                last_error,
            )
            if attempt < max_attempts:
                await asyncio.sleep(2 ** (attempt - 1))

        return False, max_attempts, last_error
