"""SMTP email sender with up to 3 retry attempts and exponential backoff."""

import asyncio
import html
import logging
import smtplib
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid, parseaddr
from typing import Tuple

from app.config import Settings

logger = logging.getLogger(__name__)


def build_email_message(
    sender: str,
    to_email: str,
    subject: str,
    body: str,
    sender_name: str = "Zodiac HR Consultants",
) -> EmailMessage:
    """Construct an RFC-compliant multipart email with Message-ID, Date, and Reply-To."""
    display, addr = parseaddr(sender)
    from_addr = addr or sender.strip()
    domain = from_addr.split("@", 1)[1] if "@" in from_addr else "gmail.com"

    msg = EmailMessage()
    msg["From"] = formataddr((display or sender_name, from_addr))
    msg["To"] = to_email.strip()
    msg["Reply-To"] = from_addr
    msg["Subject"] = subject.strip()
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain=domain)

    clean_body = body.strip()
    msg.set_content(clean_body)

    paragraphs = "".join(
        f"<p style=\"margin:0 0 12px 0;line-height:1.55;\">{html.escape(p).replace(chr(10), '<br>')}</p>"
        for p in clean_body.split("\n\n")
        if p.strip()
    )
    html_body = (
        "<!doctype html><html><body style=\"font-family:Arial,Helvetica,sans-serif;"
        "font-size:14px;color:#1f2937;background:#ffffff;\">"
        f"{paragraphs}</body></html>"
    )
    msg.add_alternative(html_body, subtype="html")
    return msg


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
    msg = build_email_message(sender=sender, to_email=to_email, subject=subject, body=body)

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

