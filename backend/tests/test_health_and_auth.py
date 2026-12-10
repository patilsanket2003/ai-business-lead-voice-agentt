"""Tests for two-step email+OTP login, rate limits, 12h httpOnly session cookie, and RBAC."""

from datetime import datetime, timedelta, timezone
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.services import login_otp
from app.services.sarvam_client import SarvamClient


def _make_test_client(fake_sb):
    login_otp.ip_login_limiter.reset()
    login_otp.user_login_limiter.reset()
    login_otp.ip_verify_limiter.reset()
    login_otp.user_verify_limiter.reset()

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
    app.state.sarvam = SarvamClient(cfg)
    return TestClient(app, base_url="https://testserver", raise_server_exceptions=False)


def test_health_endpoint(fake_sb):
    client = _make_test_client(fake_sb)
    res = client.get("/api/health")
    assert res.status_code == 200
    assert res.json()["status"] == "ok"


def test_protected_routes_require_backend_cookie(fake_sb):
    client = _make_test_client(fake_sb)
    assert client.get("/api/me").status_code == 401
    # Even a raw bearer header without the 2FA session cookie must be rejected
    assert client.get("/api/me", headers={"Authorization": "Bearer fake-jwt"}).status_code == 401


def test_two_step_login_full_flow_and_single_use(fake_sb, monkeypatch):
    sent_emails = []

    async def fake_send_email(settings, to_email, subject, body, max_attempts=3):
        sent_emails.append((to_email, subject, body))
        return True, 1, ""

    monkeypatch.setattr("app.routers.auth_users.send_email_with_retry", fake_send_email)

    fake_sb.auth_passwords["sanket@zodiac.in"] = {"id": "u-admin", "password": "StrongPassword1!"}
    fake_sb.tables["app_users"].append(
        {"id": "u-admin", "full_name": "Sanket Patil", "role": "admin", "active": True}
    )
    # Seed a >24h old code to verify cleanup runs automatically
    old_ts = (datetime.now(timezone.utc) - timedelta(hours=26)).isoformat()
    fake_sb.tables["login_codes"].append(
        {
            "id": "old-1",
            "user_id": "u-admin",
            "code_hash": "deadbeef",
            "expires_at": old_ts,
            "attempts": 0,
            "created_at": old_ts,
        }
    )

    client = _make_test_client(fake_sb)

    # Step 1
    r1 = client.post(
        "/api/auth/login-step1",
        json={"email": "sanket@zodiac.in", "password": "StrongPassword1!"},
    )
    assert r1.status_code == 200
    challenge_token = r1.json()["challenge_token"]
    assert len(sent_emails) == 1

    # Extract 6-digit code from emailed body and verify DB stored ONLY its hash
    body_text = sent_emails[0][2]
    otp_code = next(tok for tok in body_text.split() if tok.isdigit() and len(tok) == 6)
    assert all(row["id"] != "old-1" for row in fake_sb.tables["login_codes"])
    stored_row = fake_sb.tables["login_codes"][0]
    assert stored_row["code_hash"] != otp_code
    assert len(stored_row["code_hash"]) == 64

    # 60-second resend cooldown must block immediate resend
    r_resend = client.post("/api/auth/resend-code", json={"challenge_token": challenge_token})
    assert r_resend.status_code == 429

    # Step 2: verify code & check httpOnly, Secure, SameSite=strict, 12h cookie
    r2 = client.post(
        "/api/auth/verify-code",
        json={"challenge_token": challenge_token, "code": otp_code},
    )
    assert r2.status_code == 200
    set_cookie = r2.headers.get("set-cookie", "")
    assert "zodiac_session=" in set_cookie
    assert "HttpOnly" in set_cookie
    assert "Secure" in set_cookie
    assert "SameSite=strict" in set_cookie.replace("SameSite=Strict", "SameSite=strict")
    assert "Max-Age=43200" in set_cookie

    # Authenticated /api/me and admin /api/users work with cookie
    assert client.get("/api/me").status_code == 200
    assert client.get("/api/users").status_code == 200

    # Code is single-use: second verify with same code must fail
    r2_again = client.post(
        "/api/auth/verify-code",
        json={"challenge_token": challenge_token, "code": otp_code},
    )
    assert r2_again.status_code == 401


def test_wrong_attempts_cancel_code_after_5_tries(fake_sb, monkeypatch):
    async def fake_send_email(settings, to_email, subject, body, max_attempts=3):
        return True, 1, ""

    monkeypatch.setattr("app.routers.auth_users.send_email_with_retry", fake_send_email)

    fake_sb.auth_passwords["emp@zodiac.in"] = {"id": "u-emp", "password": "Password123!"}
    fake_sb.tables["app_users"].append(
        {"id": "u-emp", "full_name": "Employee", "role": "employee", "active": True}
    )

    client = _make_test_client(fake_sb)
    r1 = client.post("/api/auth/login-step1", json={"email": "emp@zodiac.in", "password": "Password123!"})
    assert r1.status_code == 200
    challenge_token = r1.json()["challenge_token"]

    for attempt in range(5):
        res = client.post(
            "/api/auth/verify-code",
            json={"challenge_token": challenge_token, "code": "000000"},
        )
        assert res.status_code == 401
        if attempt == 4:
            assert "cancelled" in res.json()["detail"].lower()

    assert fake_sb.tables["login_codes"][0]["used_at"] is not None
    assert fake_sb.tables["login_codes"][0]["attempts"] == 5


def test_inactive_user_and_non_admin_rbac(fake_sb, monkeypatch):
    async def fake_send_email(settings, to_email, subject, body, max_attempts=3):
        return True, 1, ""

    monkeypatch.setattr("app.routers.auth_users.send_email_with_retry", fake_send_email)

    # Inactive user blocked in Step 1
    fake_sb.auth_passwords["inactive@zodiac.in"] = {"id": "u-inact", "password": "Password123!"}
    fake_sb.tables["app_users"].append(
        {"id": "u-inact", "full_name": "Inactive", "role": "employee", "active": False}
    )
    client = _make_test_client(fake_sb)
    r_inact = client.post(
        "/api/auth/login-step1",
        json={"email": "inactive@zodiac.in", "password": "Password123!"},
    )
    assert r_inact.status_code == 403

    # Active employee can access /api/me after OTP, but gets 403 on admin /api/users
    sent = []

    async def capture_email(settings, to_email, subject, body, max_attempts=3):
        sent.append(body)
        return True, 1, ""

    monkeypatch.setattr("app.routers.auth_users.send_email_with_retry", capture_email)
    fake_sb.auth_passwords["emp2@zodiac.in"] = {"id": "u-emp2", "password": "Password123!"}
    fake_sb.tables["app_users"].append(
        {"id": "u-emp2", "full_name": "Active Emp", "role": "employee", "active": True}
    )
    r1 = client.post("/api/auth/login-step1", json={"email": "emp2@zodiac.in", "password": "Password123!"})
    otp = next(tok for tok in sent[0].split() if tok.isdigit() and len(tok) == 6)
    r2 = client.post("/api/auth/verify-code", json={"challenge_token": r1.json()["challenge_token"], "code": otp})
    assert r2.status_code == 200
    assert client.get("/api/me").status_code == 200
    assert client.get("/api/users").status_code == 403


def test_expired_code_is_rejected(fake_sb, monkeypatch):
    async def fake_send_email(settings, to_email, subject, body, max_attempts=3):
        return True, 1, ""

    monkeypatch.setattr("app.routers.auth_users.send_email_with_retry", fake_send_email)

    fake_sb.auth_passwords["exp@zodiac.in"] = {"id": "u-exp", "password": "Password123!"}
    fake_sb.tables["app_users"].append(
        {"id": "u-exp", "full_name": "Exp User", "role": "admin", "active": True}
    )
    client = _make_test_client(fake_sb)
    r1 = client.post("/api/auth/login-step1", json={"email": "exp@zodiac.in", "password": "Password123!"})
    challenge_token = r1.json()["challenge_token"]

    # Expire the stored OTP
    fake_sb.tables["login_codes"][0]["expires_at"] = (
        datetime.now(timezone.utc) - timedelta(minutes=1)
    ).isoformat()
    r2 = client.post("/api/auth/verify-code", json={"challenge_token": challenge_token, "code": "123456"})
    assert r2.status_code == 401
    assert "expired" in r2.json()["detail"].lower()
