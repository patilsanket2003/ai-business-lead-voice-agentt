"""Batch call queue manager enforcing concurrency, daily cap, DNC, and pause/resume/stop."""

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Set

from app.services.lead_parser import normalize_indian_phone
from app.services.sarvam_client import (
    SarvamApiError,
    SarvamClient,
    build_initial_bot_message,
    build_safe_agent_variables,
)
from app.supabase_client import SupabaseClient

logger = logging.getLogger(__name__)


class BatchCallQueueManager:
    """In-process asyncio dispatcher for running batches safely within Sarvam limits."""

    def __init__(self, sb: SupabaseClient, sarvam: SarvamClient):
        self.sb = sb
        self.sarvam = sarvam
        self._tasks: Dict[str, asyncio.Task[None]] = {}
        self._paused: Set[str] = set()
        self._stopped: Set[str] = set()

    def is_running(self, batch_id: str) -> bool:
        task = self._tasks.get(batch_id)
        return bool(task and not task.done())

    async def start_batch(self, batch_id: str, owner_id: str) -> None:
        """Start dispatching calls for a batch in the background."""
        self._paused.discard(batch_id)
        self._stopped.discard(batch_id)
        if self.is_running(batch_id):
            return
        await self.sb.update(
            "batches",
            {"id": f"eq.{batch_id}"},
            {"status": "running", "started_at": datetime.now(timezone.utc).isoformat()},
        )
        self._tasks[batch_id] = asyncio.create_task(self._run_batch(batch_id, owner_id))

    async def pause_batch(self, batch_id: str) -> None:
        self._paused.add(batch_id)
        await self.sb.update("batches", {"id": f"eq.{batch_id}"}, {"status": "paused"})

    async def resume_batch(self, batch_id: str, owner_id: str) -> None:
        self._paused.discard(batch_id)
        await self.sb.update("batches", {"id": f"eq.{batch_id}"}, {"status": "running"})
        if not self.is_running(batch_id):
            self._tasks[batch_id] = asyncio.create_task(self._run_batch(batch_id, owner_id))

    async def stop_batch(self, batch_id: str) -> None:
        self._stopped.add(batch_id)
        self._paused.discard(batch_id)
        await self.sb.update(
            "batches",
            {"id": f"eq.{batch_id}"},
            {"status": "stopped", "finished_at": datetime.now(timezone.utc).isoformat()},
        )
        # Mark queued calls as cancelled/failed
        await self.sb.update(
            "calls",
            {"batch_id": f"eq.{batch_id}", "status": "eq.queued"},
            {"status": "failed", "outcome": "other", "outcome_note": "Batch stopped by admin"},
        )

    async def _load_runtime_settings(self) -> tuple[int, int, str, str, int]:
        """Load limits, branding, and Sarvam app version from settings table."""
        rows = await self.sb.select("settings", columns="key,value")
        cfg = {r["key"]: r["value"] for r in rows}
        max_conc = int(cfg.get("max_concurrent_calls", 4) or 4)
        max_conc = max(1, min(4, max_conc))
        daily_cap = int(cfg.get("daily_call_cap", 100) or 100)
        daily_cap = max(1, daily_cap)
        agent_name = str(cfg.get("agent_name") or "Aarav")
        company_name = str(cfg.get("company_name") or "Zodiac HR Consultants")
        app_version = int(cfg.get("sarvam_app_version") or getattr(self.sarvam, "app_version", 1) or 1)
        return max_conc, daily_cap, agent_name, company_name, app_version

    async def _load_limits(self) -> tuple[int, int]:
        """Load max_concurrent_calls (1..4) and daily_call_cap from settings table."""
        max_conc, daily_cap, _, _, _ = await self._load_runtime_settings()
        return max_conc, daily_cap

    async def _calls_made_today(self) -> int:
        """Count calls actually dialed/started since start of today (UTC)."""
        today_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
        rows = await self.sb.select(
            "calls",
            columns="id",
            filters={"started_at": f"gte.{today_start}"},
        )
        return len(rows)

    async def _active_calls_count(self) -> int:
        """Count calls currently dialing or in progress across all batches."""
        rows = await self.sb.select(
            "calls",
            columns="id",
            filters={"status": "in.(dialing,in_progress)"},
        )
        return len(rows)

    async def _is_dnc(self, lead: Dict[str, Any]) -> bool:
        """Verify lead is not marked do_not_call and its phone is not in do_not_call table."""
        if lead.get("do_not_call"):
            return True
        norm = normalize_indian_phone(lead.get("phone")) or str(lead.get("phone") or "").strip()
        if not norm:
            return True
        hits = await self.sb.select("do_not_call", columns="phone", filters={"phone": f"eq.{norm}"}, limit=1)
        return len(hits) > 0

    async def _run_batch(self, batch_id: str, owner_id: str) -> None:
        """Background loop dispatching queued calls while respecting concurrency & daily cap."""
        logger.info("Starting batch queue loop for batch=%s", batch_id)
        try:
            leads = await self.sb.select(
                "leads",
                filters={"batch_id": f"eq.{batch_id}"},
                order="created_at.asc",
            )
            existing_calls = await self.sb.select(
                "calls",
                columns="id,lead_id,status",
                filters={"batch_id": f"eq.{batch_id}"},
            )
            calls_by_lead = {c["lead_id"]: c for c in existing_calls if c.get("lead_id")}

            # Ensure every lead has an initial queued call record
            for lead in leads:
                if lead["id"] not in calls_by_lead:
                    created = await self.sb.insert(
                        "calls",
                        {
                            "lead_id": lead["id"],
                            "batch_id": batch_id,
                            "owner_id": owner_id,
                            "status": "queued",
                        },
                    )
                    if created:
                        calls_by_lead[lead["id"]] = created[0]

            for lead in leads:
                if batch_id in self._stopped:
                    break

                # Wait while paused
                while batch_id in self._paused and batch_id not in self._stopped:
                    await asyncio.sleep(2.0)

                if batch_id in self._stopped:
                    break

                call_row = calls_by_lead.get(lead["id"])
                if not call_row or call_row.get("status") != "queued":
                    continue

                # Strict Do Not Call check right before dialing
                if await self._is_dnc(lead):
                    await self.sb.update(
                        "calls",
                        {"id": f"eq.{call_row['id']}"},
                        {
                            "status": "failed",
                            "outcome": "do_not_call",
                            "outcome_note": "Skipped: Do Not Call",
                            "ended_at": datetime.now(timezone.utc).isoformat(),
                        },
                    )
                    await self.sb.update(
                        "leads",
                        {"id": f"eq.{lead['id']}"},
                        {"do_not_call": True, "last_outcome": "do_not_call"},
                    )
                    continue

                max_conc, daily_cap, agent_name, company_name, app_version = await self._load_runtime_settings()

                # Daily cap enforcement
                if await self._calls_made_today() >= daily_cap:
                    logger.warning("Daily call cap (%d) reached; pausing batch %s", daily_cap, batch_id)
                    await self.pause_batch(batch_id)
                    break

                # Concurrency enforcement
                while await self._active_calls_count() >= max_conc:
                    if batch_id in self._stopped:
                        break
                    await asyncio.sleep(2.0)

                if batch_id in self._stopped:
                    break

                # Dial via Sarvam Voice Agents
                to_phone = normalize_indian_phone(lead.get("phone")) or lead.get("phone")
                variables = build_safe_agent_variables(lead)
                greeting = build_initial_bot_message(
                    lead, agent_name=agent_name, company_name=company_name
                )
                await self.sb.update(
                    "calls",
                    {"id": f"eq.{call_row['id']}"},
                    {"status": "dialing", "started_at": datetime.now(timezone.utc).isoformat()},
                )
                try:
                    res = await self.sarvam.create_outbound_call(
                        to_phone=to_phone,
                        agent_variables=variables,
                        initial_bot_message=greeting,
                        app_version=app_version,
                        metadata={
                            "call_id": call_row["id"],
                            "lead_id": lead["id"],
                            "batch_id": batch_id,
                        },
                    )
                    attempt_id = res.get("attempt_id")
                    await self.sb.update(
                        "calls",
                        {"id": f"eq.{call_row['id']}"},
                        {"status": "in_progress", "provider_call_id": attempt_id},
                    )
                    # Gentle pacing (~1 call every 3.5s => well below 20/min)
                    await asyncio.sleep(3.5)
                except SarvamApiError as exc:
                    logger.error("Failed placing Sarvam call for lead=%s: %s", lead["id"], exc)
                    await self.sb.update(
                        "calls",
                        {"id": f"eq.{call_row['id']}"},
                        {
                            "status": "failed",
                            "outcome": "technical_glitch",
                            "outcome_note": str(exc)[:400],
                            "error": str(exc)[:500],
                            "ended_at": datetime.now(timezone.utc).isoformat(),
                        },
                    )

            # Wait briefly or mark batch completed if nothing remains queued/active
            if batch_id not in self._stopped and batch_id not in self._paused:
                await self.sb.update(
                    "batches",
                    {"id": f"eq.{batch_id}"},
                    {"status": "completed", "finished_at": datetime.now(timezone.utc).isoformat()},
                )
        except Exception:
            logger.exception("Unhandled error in batch queue loop batch=%s", batch_id)
            await self.sb.update(
                "batches",
                {"id": f"eq.{batch_id}"},
                {"status": "paused"},
            )
