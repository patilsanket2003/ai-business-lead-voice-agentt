"""Shared pytest fixtures and lightweight in-memory mocks."""

import sys
from datetime import datetime, timezone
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
            "login_codes": [],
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
        self.auth_passwords: Dict[str, Dict[str, str]] = {}

    async def close(self) -> None:
        return None

    def _matches(self, row: Dict[str, Any], filters: Optional[Dict[str, str]]) -> bool:
        if not filters:
            return True
        for col, expr in filters.items():
            val = row.get(col)
            if expr == "is.null":
                if val is not None:
                    return False
            elif expr.startswith("eq."):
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
            elif expr.startswith("lt."):
                if str(val or "") >= expr[3:]:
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
        if order:
            col, _, direction = order.partition(".")
            rows.sort(key=lambda r: str(r.get(col) or ""), reverse=(direction == "desc"))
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
            if "created_at" not in row and table in {"login_codes", "app_users", "batches", "leads", "calls", "followups"}:
                row["created_at"] = datetime.now(timezone.utc).isoformat()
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

    async def sign_in_with_password(self, email: str, password: str) -> Dict[str, Any]:
        from app.supabase_client import SupabaseError

        rec = self.auth_passwords.get(email.lower())
        if not rec or rec["password"] != password:
            raise SupabaseError(400, "Invalid login credentials")
        return {"user": {"id": rec["id"], "email": email.lower()}}

    async def get_user_from_jwt(self, access_token: str) -> Dict[str, Any]:
        if access_token not in self.auth_tokens:
            from app.supabase_client import SupabaseError
            raise SupabaseError(401, "Invalid JWT")
        return self.auth_tokens[access_token]

    async def admin_list_users(self) -> List[Dict[str, Any]]:
        return [
            {"id": v["id"], "email": email}
            for email, v in self.auth_passwords.items()
        ]

    async def upload_bytes(
        self,
        bucket: str,
        object_path: str,
        data: bytes,
        content_type: str = "audio/wav",
    ) -> str:
        self.uploaded_files[f"{bucket}/{object_path}"] = data
        return object_path

    async def download_bytes(self, bucket: str, object_path: str) -> bytes:
        key = f"{bucket}/{object_path}"
        if key not in self.uploaded_files:
            from app.supabase_client import SupabaseError
            raise SupabaseError(404, "Object not found")
        return self.uploaded_files[key]

    async def create_signed_url(self, bucket: str, object_path: str, expires_in: int = 3600) -> str:
        return f"https://signed.local/{bucket}/{object_path}?exp={expires_in}"


@pytest.fixture
def fake_sb():
    return FakeSupabase()
