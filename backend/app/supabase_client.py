"""Lightweight async Supabase client over PostgREST, GoTrue Auth, and Storage APIs.

Using direct httpx calls keeps dependencies lean (critical for a 2 GB RAM Lightsail VM)
and gives full control over timeouts, retries, and service-role headers.
"""

from typing import Any, Dict, List, Optional
from urllib.parse import quote
import httpx

from app.config import Settings


class SupabaseError(RuntimeError):
    """Raised when a Supabase REST, Auth, or Storage request fails."""

    def __init__(self, status_code: int, message: str):
        self.status_code = status_code
        super().__init__(f"Supabase error {status_code}: {message}")


class SupabaseClient:
    """Async client for Supabase PostgREST, Auth Admin, and Storage."""

    def __init__(self, settings: Settings):
        self.base_url = settings.supabase_url.rstrip("/")
        self.service_key = settings.supabase_service_key
        self.anon_key = settings.supabase_anon_key or settings.supabase_service_key
        self._http = httpx.AsyncClient(timeout=20.0)

    async def close(self) -> None:
        await self._http.aclose()

    def _service_headers(self, extra: Optional[Dict[str, str]] = None) -> Dict[str, str]:
        headers = {
            "apikey": self.service_key,
            "Authorization": f"Bearer {self.service_key}",
            "Content-Type": "application/json",
        }
        if extra:
            headers.update(extra)
        return headers

    async def select(
        self,
        table: str,
        columns: str = "*",
        filters: Optional[Dict[str, str]] = None,
        order: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """Query rows from a public table using PostgREST query parameters."""
        params: Dict[str, Any] = {"select": columns}
        if filters:
            params.update(filters)
        if order:
            params["order"] = order
        if limit is not None:
            params["limit"] = str(limit)
        if offset is not None:
            params["offset"] = str(offset)

        resp = await self._http.get(
            f"{self.base_url}/rest/v1/{table}",
            params=params,
            headers=self._service_headers(),
        )
        if resp.status_code >= 400:
            raise SupabaseError(resp.status_code, resp.text)
        return resp.json()

    async def insert(
        self,
        table: str,
        payload: Any,
        upsert: bool = False,
        on_conflict: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Insert or upsert one or more rows and return created rows."""
        prefer = "return=representation"
        if upsert:
            prefer = "resolution=merge-duplicates,return=representation"
        params = {"on_conflict": on_conflict} if on_conflict else {}
        resp = await self._http.post(
            f"{self.base_url}/rest/v1/{table}",
            params=params,
            json=payload,
            headers=self._service_headers({"Prefer": prefer}),
        )
        if resp.status_code >= 400:
            raise SupabaseError(resp.status_code, resp.text)
        return resp.json()

    async def update(
        self,
        table: str,
        filters: Dict[str, str],
        payload: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        """Update rows matching PostgREST filters and return updated rows."""
        resp = await self._http.patch(
            f"{self.base_url}/rest/v1/{table}",
            params=filters,
            json=payload,
            headers=self._service_headers({"Prefer": "return=representation"}),
        )
        if resp.status_code >= 400:
            raise SupabaseError(resp.status_code, resp.text)
        return resp.json()

    async def delete(self, table: str, filters: Dict[str, str]) -> List[Dict[str, Any]]:
        """Delete rows matching PostgREST filters."""
        resp = await self._http.delete(
            f"{self.base_url}/rest/v1/{table}",
            params=filters,
            headers=self._service_headers({"Prefer": "return=representation"}),
        )
        if resp.status_code >= 400:
            raise SupabaseError(resp.status_code, resp.text)
        return resp.json()

    # --- Auth helpers ---

    async def get_user_from_jwt(self, access_token: str) -> Dict[str, Any]:
        """Verify a user's Supabase access token by querying GoTrue /auth/v1/user."""
        resp = await self._http.get(
            f"{self.base_url}/auth/v1/user",
            headers={
                "apikey": self.anon_key,
                "Authorization": f"Bearer {access_token}",
            },
        )
        if resp.status_code >= 400:
            raise SupabaseError(resp.status_code, resp.text)
        return resp.json()

    async def sign_in_with_password(self, email: str, password: str) -> Dict[str, Any]:
        """Verify email and password against Supabase GoTrue password grant."""
        resp = await self._http.post(
            f"{self.base_url}/auth/v1/token?grant_type=password",
            json={"email": email, "password": password},
            headers={
                "apikey": self.anon_key,
                "Content-Type": "application/json",
            },
        )
        if resp.status_code >= 400:
            raise SupabaseError(resp.status_code, resp.text)
        return resp.json()

    async def admin_list_users(self) -> List[Dict[str, Any]]:
        """List users from Supabase Auth Admin API."""
        resp = await self._http.get(
            f"{self.base_url}/auth/v1/admin/users",
            headers=self._service_headers(),
        )
        if resp.status_code >= 400:
            raise SupabaseError(resp.status_code, resp.text)
        return resp.json().get("users", [])

    async def admin_create_user(
        self,
        email: str,
        password: str,
        full_name: str,
        role: str = "employee",
    ) -> Dict[str, Any]:
        """Create a pre-confirmed user in Supabase Auth (admin-only, no self-signup)."""
        resp = await self._http.post(
            f"{self.base_url}/auth/v1/admin/users",
            json={
                "email": email,
                "password": password,
                "email_confirm": True,
                "user_metadata": {"full_name": full_name, "role": role},
            },
            headers=self._service_headers(),
        )
        if resp.status_code >= 400:
            raise SupabaseError(resp.status_code, resp.text)
        return resp.json()

    # --- Storage helpers ---

    async def upload_bytes(
        self,
        bucket: str,
        object_path: str,
        data: bytes,
        content_type: str = "audio/wav",
    ) -> str:
        """Upload raw bytes to a private Supabase Storage bucket."""
        encoded_path = quote(object_path, safe="/")
        resp = await self._http.post(
            f"{self.base_url}/storage/v1/object/{bucket}/{encoded_path}",
            content=data,
            headers={
                "apikey": self.service_key,
                "Authorization": f"Bearer {self.service_key}",
                "Content-Type": content_type,
                "x-upsert": "true",
            },
        )
        if resp.status_code >= 400:
            raise SupabaseError(resp.status_code, resp.text)
        return object_path

    async def download_bytes(self, bucket: str, object_path: str) -> bytes:
        """Download raw bytes from a private Supabase Storage bucket."""
        encoded_path = quote(object_path, safe="/")
        resp = await self._http.get(
            f"{self.base_url}/storage/v1/object/{bucket}/{encoded_path}",
            headers={
                "apikey": self.service_key,
                "Authorization": f"Bearer {self.service_key}",
            },
            timeout=45.0,
        )
        if resp.status_code >= 400:
            raise SupabaseError(resp.status_code, resp.text)
        return resp.content

    async def create_signed_url(self, bucket: str, object_path: str, expires_in: int = 3600) -> str:
        """Create a short-lived signed URL for private bucket playback."""
        encoded_path = quote(object_path, safe="/")
        resp = await self._http.post(
            f"{self.base_url}/storage/v1/object/sign/{bucket}/{encoded_path}",
            json={"expiresIn": expires_in},
            headers=self._service_headers(),
        )
        if resp.status_code >= 400:
            raise SupabaseError(resp.status_code, resp.text)
        signed_path = resp.json().get("signedURL", "")
        if signed_path.startswith("http"):
            return signed_path
        if not signed_path.startswith("/storage/v1"):
            signed_path = f"/storage/v1{signed_path}"
        return f"{self.base_url}{signed_path}"

