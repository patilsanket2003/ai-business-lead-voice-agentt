"""Shared pytest fixtures and lightweight in-memory mocks."""

import sys
from pathlib import Path
from typing import Any, Dict, List, Optional
import pytest

# Ensure backend/ is on sys.path
BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


class FakeSupabase:
    """In-memory mock matching SupabaseClient's async interface for unit tests."""

    def __init__(self):
        self.tables: Dict[str, List[Dict[str, Any]]] = {
            "app_users": [],
            "batches": [],
            "leads": [],
            "calls": [],
            "do_not_call": [],
            "followups": [],
            "message_templates": [],
            "settings": [
                {"key": "company_name", "value": "Zodiac HR Consultants"},
                {"key": "agent_name", "value": "Zodiac Voice Assistant"},
                {"key": "max_concurrent_calls", "value": 4},
                {"key": "daily_call_cap", "value": 100},
                {"key": "followup_mode", "value": "approval"},
            ],
        }
        self.uploaded_files: Dict[str, bytes] = {}
        self.auth_tokens: Dict[str, Dict[str, Any]] = {}

    async def close(self) -> None:
        return None

    def _matches(self, row: Dict[str, Any], filters: Optional[Dict[str, str]]) -> bool:
        if not filters:
            return True
        for col, expr in filters.items():
            val = row.get(col)
            if expr.startswith("eq."):
                target = expr[3:]
                if target == "true":
                    if val is not True:
                        return False
                elif target == "false":
                    if val is not False:
                        return False
                elif str(val) != target:
                    return False
            elif expr.startswith("in.(") and expr.endswith(")"):
                opts = expr[4:-1].split(",")
                if str(val) not in opts:
                    return False
            elif expr.startswith("gte."):
                if str(val or "") < expr[4:]:
                    return False
        return True

    async def select(
        self,
        table: str,
        columns: str = "*",
        filters: Optional[Dict[str, str]] = None,
        order: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        rows = [dict(r) for r in self.tables.get(table, []) if self._matches(r, filters)]
        if limit is not None:
            rows = rows[:limit]
        return rows

    async def insert(
        self,
        table: str,
        payload: Any,
        upsert: bool = False,
        on_conflict: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        items = payload if isinstance(payload, list) else [payload]
        created: List[Dict[str, Any]] = []
        tbl = self.tables.setdefault(table, [])
        for idx, item in enumerate(items):
            row = dict(item)
            if "id" not in row and table not in {"settings", "do_not_call"}:
                row["id"] = f"{table}-{len(tbl) + idx + 1}"
            if upsert and on_conflict and on_conflict in row:
                tbl[:] = [r for r in tbl if r.get(on_conflict) != row[on_conflict]]
            tbl.append(row)
            created.append(dict(row))
        return created

    async def update(
        self,
        table: str,
        filters: Dict[str, str],
        payload: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        updated: List[Dict[str, Any]] = []
        for r in self.tables.get(table, []):
            if self._matches(r, filters):
                r.update(payload)
                updated.append(dict(r))
        return updated

    async def delete(self, table: str, filters: Dict[str, str]) -> List[Dict[str, Any]]:
        kept, removed = [], []
        for r in self.tables.get(table, []):
            if self._matches(r, filters):
                removed.append(r)
            else:
                kept.append(r)
        self.tables[table] = kept
        return removed

    async def get_user_from_jwt(self, access_token: str) -> Dict[str, Any]:
        if access_token not in self.auth_tokens:
            from app.supabase_client import SupabaseError
            raise SupabaseError(401, "Invalid JWT")
        return self.auth_tokens[access_token]

    async def admin_list_users(self) -> List[Dict[str, Any]]:
        return [{"id": v["id"], "email": v.get("email", "")} for v in self.auth_tokens.values()]

    async def upload_bytes(
        self,
        bucket: str,
        object_path: str,
        data: bytes,
        content_type: str = "audio/wav",
    ) -> str:
        self.uploaded_files[f"{bucket}/{object_path}"] = data
        return object_path

    async def create_signed_url(self, bucket: str, object_path: str, expires_in: int = 3600) -> str:
        return f"https://signed.local/{bucket}/{object_path}?exp={expires_in}"


@pytest.fixture
def fake_sb():
    return FakeSupabase()

