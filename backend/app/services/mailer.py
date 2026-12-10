"""SMTP email sender with up to 3 retry attempts and exponential backoff."""

import asyncio
import logging
import smtplib
from email.message import EmailMessage
from typing import Tuple

from app.config import Settings

logger = logging.getLogger(__name__)


def _send_smtp_sync(
    host: str,
    port: int,
    user: str,
    password: str,
    sender: str,
    to_email: str,
    subject: str,
    body: str,
) -> None:
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = to_email
    msg["Subject"] = subject
    msg.set_content(body)

    clean_password = password.replace(" ", "").strip()
    if port == 465:
        with smtplib.SMTP_SSL(host, port, timeout=20) as server:
            server.ehlo()
            server.login(user.strip(), clean_password)
            server.send_message(msg)
    else:
        with smtplib.SMTP(host, port, timeout=20) as server:
            server.ehlo()
            server.starttls()
            server.ehlo()
            try:
                server.login(user.strip(), clean_password)
            except smtplib.SMTPServerDisconnected as exc:
                raise smtplib.SMTPAuthenticationError(
                    535, b"SMTP authentication failed (check SMTP_USER and Gmail App Password)"
                ) from exc
            server.send_message(msg)


async def send_email_with_retry(
    settings: Settings,
    to_email: str,
    subject: str,
    body: str,
    max_attempts: int = 3,
) -> Tuple[bool, int, str]:
    """Send an email via SMTP with up to 3 attempts and backoff.

    Returns (success, attempts_made, last_error).
    """
    if not settings.smtp_user or not settings.smtp_password:
        return False, 1, "SMTP credentials not configured (SMTP_USER / SMTP_PASSWORD)"
    if not to_email:
        return False, 1, "Lead has no email address"

    sender = settings.smtp_from or settings.smtp_user
    last_error = ""
    for attempt in range(1, max_attempts + 1):
        try:
            await asyncio.to_thread(
                _send_smtp_sync,
                settings.smtp_host,
                settings.smtp_port,
                settings.smtp_user,
                settings.smtp_password,
                sender,
                to_email,
                subject,
                body,
            )
            return True, attempt, ""
        except Exception as exc:
            last_error = str(exc)
            logger.warning("SMTP attempt %d/%d failed for %s: %s", attempt, max_attempts, to_email, exc)
            if attempt < max_attempts:
                await asyncio.sleep(2 ** (attempt - 1))

    return False, max_attempts, last_error

