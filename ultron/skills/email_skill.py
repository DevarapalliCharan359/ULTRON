"""Email skill for ULTRON: IMAP inbox reading, SMTP TLS sending, and mailto: fallback."""

from __future__ import annotations

import email
import imaplib
import smtplib
import urllib.parse
import webbrowser
from email.header import decode_header
from email.message import EmailMessage
from typing import Any

from ultron.config import EmailConfig


def _decode_mime(value: str | None) -> str:
    if not value:
        return ""
    parts = decode_header(value)
    out = []
    for chunk, charset in parts:
        if isinstance(chunk, bytes):
            out.append(chunk.decode(charset or "utf-8", errors="replace"))
        else:
            out.append(str(chunk))
    return "".join(out)


def is_email_configured(cfg: EmailConfig) -> bool:
    """Return True if SMTP/IMAP email credentials are populated."""
    return bool(cfg.email_address.strip() and cfg.app_password.strip())


def send_email(
    cfg: EmailConfig,
    to_addr: str,
    subject: str,
    body: str,
) -> dict[str, Any]:
    """Send an email over SMTP with TLS, or open a mailto: draft if unconfigured."""
    import re

    if not isinstance(to_addr, str) or not to_addr.strip():
        return {"ok": False, "message": "Recipient email address is required."}
    to_clean = to_addr.strip()
    to_addr = to_clean
    subject = "" if subject is None else str(subject)
    body = "" if body is None else str(body)
    if any(ch in to_addr or ch in subject for ch in ("\r", "\n")):
        return {"ok": False, "message": "Invalid header newline characters detected; email aborted."}
    if not re.fullmatch(r"[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+", to_clean):
        return {"ok": False, "message": f"Invalid recipient email address: '{to_addr}'."}

    if not is_email_configured(cfg):
        params = urllib.parse.urlencode({"subject": subject, "body": body})
        mailto_url = f"mailto:{urllib.parse.quote(to_clean)}?{params}"
        opened = bool(webbrowser.open(mailto_url))
        if not opened:
            return {
                "ok": False,
                "mode": "mailto",
                "message": (
                    f"SMTP credentials are not configured and could not open default mail client for {to_clean}. "
                    "Add your Email + App Password in Settings to send directly from ULTRON."
                ),
            }
        return {
            "ok": True,
            "mode": "mailto",
            "message": (
                f"SMTP credentials are not configured yet. Opened default mail client draft to {to_clean}. "
                "Add your Email + App Password in Settings to send directly from ULTRON."
            ),
        }

    msg = EmailMessage()
    msg["From"] = cfg.email_address
    msg["To"] = to_clean
    msg["Subject"] = subject or "(No Subject)"
    msg.set_content(body or "")

    try:
        if int(cfg.smtp_port) == 465:
            with smtplib.SMTP_SSL(cfg.smtp_host, int(cfg.smtp_port), timeout=20) as server:
                server.login(cfg.email_address, cfg.app_password)
                server.send_message(msg)
        else:
            with smtplib.SMTP(cfg.smtp_host, int(cfg.smtp_port), timeout=20) as server:
                server.ehlo()
                server.starttls()
                server.ehlo()
                server.login(cfg.email_address, cfg.app_password)
                server.send_message(msg)
        return {
            "ok": True,
            "mode": "smtp",
            "message": f"Email sent to {to_clean} with subject '{msg['Subject']}'.",
        }
    except (OSError, smtplib.SMTPException) as exc:
        return {"ok": False, "mode": "smtp", "message": f"Failed to send email: {exc}"}


def read_recent_emails(cfg: EmailConfig, limit: int = 5) -> dict[str, Any]:
    """Fetch recent inbox messages via IMAP."""
    if not is_email_configured(cfg):
        return {
            "ok": False,
            "messages": [],
            "message": (
                "Email credentials are not configured yet. Open Settings in ULTRON to enter "
                "your email address and App Password (for Gmail/Outlook IMAP)."
            ),
        }

    try:
        with imaplib.IMAP4_SSL(cfg.imap_host, int(cfg.imap_port), timeout=15) as mail:
            mail.login(cfg.email_address, cfg.app_password)
            mail.select("INBOX", readonly=True)
            status, data = mail.search(None, "ALL")
            if status != "OK" or not data or not data[0]:
                return {"ok": True, "messages": [], "message": "Inbox is empty."}

            safe_limit = max(1, min(100, int(limit)))
            ids = data[0].split()[-safe_limit:]
            results: list[dict[str, str]] = []
            for msg_id in reversed(ids):
                st, msg_data = mail.fetch(msg_id, "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)])")
                if st != "OK" or not msg_data:
                    continue
                raw_bytes = msg_data[0][1] if isinstance(msg_data[0], tuple) else b""
                parsed = email.message_from_bytes(raw_bytes)
                results.append(
                    {
                        "from": _decode_mime(parsed.get("From")),
                        "subject": _decode_mime(parsed.get("Subject")) or "(No Subject)",
                        "date": _decode_mime(parsed.get("Date")),
                    }
                )
            return {
                "ok": True,
                "messages": results,
                "message": f"Fetched {len(results)} recent inbox message(s).",
            }
    except (OSError, imaplib.IMAP4.error) as exc:
        return {"ok": False, "messages": [], "message": f"IMAP error: {exc}"}
