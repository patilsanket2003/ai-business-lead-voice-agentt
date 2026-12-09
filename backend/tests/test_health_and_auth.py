"""Tests for /api/health, JWT verification, active app_users check, and admin role guards."""

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.services.sarvam_client import SarvamClient


def _make_test_client(fake_sb):
    app = create_app()
    cfg = Settings(
        supabase_url="https://example.supabase.co",
        supabase_service_key="test-service-key",
        public_url="https://sanketpatil.duckdns.org",
        sarvam_webhook_secret="test-secret",
    )
    app.state.settings = cfg
    app.state.supabase = fake_sb
    app.state.sarvam = SarvamClient(cfg)
    return TestClient(app, raise_server_exceptions=False)


def test_health_endpoint(fake_sb):
    client = _make_test_client(fake_sb)
    res = client.get("/api/health")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ok"
    assert body["supabase_configured"] is True


def test_protected_route_requires_token(fake_sb):
    client = _make_test_client(fake_sb)
    res = client.get("/api/me")
    assert res.status_code == 401


def test_inactive_user_is_blocked(fake_sb):
    fake_sb.auth_tokens["tok-inactive"] = {"id": "u-1", "email": "emp@zodiac.in"}
    fake_sb.tables["app_users"].append(
        {"id": "u-1", "full_name": "Inactive User", "role": "employee", "active": False}
    )
    client = _make_test_client(fake_sb)
    res = client.get("/api/me", headers={"Authorization": "Bearer tok-inactive"})
    assert res.status_code == 403
    assert "deactivated" in res.json()["detail"].lower()


def test_non_admin_cannot_access_users_route(fake_sb):
    fake_sb.auth_tokens["tok-emp"] = {"id": "u-2", "email": "emp2@zodiac.in"}
    fake_sb.tables["app_users"].append(
        {"id": "u-2", "full_name": "Employee", "role": "employee", "active": True}
    )
    client = _make_test_client(fake_sb)
    res = client.get("/api/users", headers={"Authorization": "Bearer tok-emp"})
    assert res.status_code == 403


def test_active_admin_can_access_me_and_users(fake_sb):
    fake_sb.auth_tokens["tok-admin"] = {"id": "u-admin", "email": "sanket@zodiac.in"}
    fake_sb.tables["app_users"].append(
        {"id": "u-admin", "full_name": "Sanket Patil", "role": "admin", "active": True}
    )
    client = _make_test_client(fake_sb)
    me_res = client.get("/api/me", headers={"Authorization": "Bearer tok-admin"})
    assert me_res.status_code == 200
    assert me_res.json()["role"] == "admin"

    users_res = client.get("/api/users", headers={"Authorization": "Bearer tok-admin"})
    assert users_res.status_code == 200
    assert len(users_res.json()["users"]) == 1

