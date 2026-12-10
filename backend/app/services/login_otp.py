"""Two-step login OTP helpers, rate limiting, constant-time hashing, and 12h session tokens."""

import hashlib
import hmac
import secrets
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from typing import Deque, Dict, Optional

import jwt

from app.supabase_client import SupabaseClient

SESSION_COOKIE_NAME = "zodiac_session"
SESSION_TTL_SECONDS = 12 * 3600  # 12 hours
OTP_EXPIRY_MINUTES = 10
OTP_MAX_ATTEMPTS = 5
OTP_RESEND_COOLDOWN_SECONDS = 60
OTP_RETENTION_HOURS = 24


class SlidingWindowRateLimiter:
    """In-memory sliding-window rate limiter keyed by IP or user identifier."""

    def __init__(self, max_requests: int, window_seconds: int):
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: Dict[str, Deque[float]] = defaultdict(deque)

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        cutoff = now - self.window_seconds
        bucket = self._hits[key]
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()
        if len(bucket) >= self.max_requests:
            return False
        bucket.append(now)
        return True

    def reset(self) -> None:
        self._hits.clear()


# Separate rate limiters for Step 1 (login/resend) and Step 2 (verify attempts)
ip_login_limiter = SlidingWindowRateLimiter(max_requests=15, window_seconds=900)
user_login_limiter = SlidingWindowRateLimiter(max_requests=8, window_seconds=900)
ip_verify_limiter = SlidingWindowRateLimiter(max_requests=25, window_seconds=900)
user_verify_limiter = SlidingWindowRateLimiter(max_requests=12, window_seconds=900)


def generate_six_digit_code() -> str:
    """Generate a cryptographically random 6-digit numeric OTP."""
    return f"{secrets.randbelow(1_000_000):06d}"


def hash_login_code(secret: str, user_id: str, code: str) -> str:
    """Hash a 6-digit login code with HMAC-SHA256 bound to APP_SECRET and user_id."""
    msg = f"{user_id}:{code}".encode("utf-8")
    return hmac.new(secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()


def verify_login_code_hash(secret: str, user_id: str, code: str, stored_hash: str) -> bool:
    """Compare the computed HMAC hash against stored_hash in constant time."""
    if not stored_hash or not code:
        return False
    expected = hash_login_code(secret, user_id, code.strip())
    return hmac.compare_digest(expected, stored_hash)


def issue_challenge_token(secret: str, user_id: str, email: str) -> str:
    """Issue a short-lived (10 min) challenge JWT for Step 2 verification only."""
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user_id,
        "email": email,
        "purpose": "otp_challenge",
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=OTP_EXPIRY_MINUTES)).timestamp()),
    }
    return jwt.encode(payload, secret, algorithm="HS256")


def verify_challenge_token(secret: str, token: str) -> Optional[Dict[str, str]]:
    """Decode and validate an otp_challenge JWT."""
    try:
        payload = jwt.decode(token, secret, algorithms=["HS256"])
    except jwt.PyJWTError:
        return None
    if payload.get("purpose") != "otp_challenge" or not payload.get("sub"):
        return None
    return {"user_id": str(payload["sub"]), "email": str(payload.get("email") or "")}


def issue_session_token(secret: str, user_id: str, email: str) -> str:
    """Issue the backend's 12-hour authenticated session JWT stored in an httpOnly cookie."""
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user_id,
        "email": email,
        "purpose": "session",
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=SESSION_TTL_SECONDS)).timestamp()),
    }
    return jwt.encode(payload, secret, algorithm="HS256")


def verify_session_token(secret: str, token: str) -> Optional[Dict[str, str]]:
    """Decode and validate a backend session JWT."""
    try:
        payload = jwt.decode(token, secret, algorithms=["HS256"])
    except jwt.PyJWTError:
        return None
    if payload.get("purpose") != "session" or not payload.get("sub"):
        return None
    return {"user_id": str(payload["sub"]), "email": str(payload.get("email") or "")}


async def cleanup_old_login_codes(sb: SupabaseClient) -> None:
    """Delete login_codes older than 24 hours."""
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=OTP_RETENTION_HOURS)).isoformat()
    await sb.delete("login_codes", {"created_at": f"lt.{cutoff}"})

