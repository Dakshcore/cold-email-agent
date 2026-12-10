"""Gmail over the two protocols it actually supports without OAuth: SMTP out, IMAP in.

Send and draft both go through one builder, so the headers are right in both: a display name on From
(a bare address reads as bulk), a Message-ID on the sending domain (not a made-up one), a real Date,
and threading headers when the email is a follow-up.

Certificates are verified on both connections. `smtplib.SMTP.starttls()` with no context is
CERT_NONE with no hostname check, which is a silent man-in-the-middle; that is not used here.
"""
from __future__ import annotations

import imaplib
import smtplib
import ssl
import time
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

from . import config


class MailError(RuntimeError):
    pass


def smtp_host() -> str:
    return config.get("SMTP_HOST") or "smtp.gmail.com"


def imap_host() -> str:
    return config.get("IMAP_HOST") or "imap.gmail.com"


def password(sender: dict) -> str:
    """The app password for SMTP/IMAP (Gmail) or the relay's password. Never the login password."""
    value = sender.get("app_password") or ""
    if not value:
        raise MailError("Set GMAIL_APP_PASSWORD (Gmail) or SMTP_PASSWORD (another provider) in .env")
    return value


def footer(sender: dict) -> str:
    """Two lines and an easy no. No postal address unless one is set (personal outreach, not bulk)."""
    lines = ["--", sender["name"]]
    if sender.get("link"):
        lines.append(sender["link"])
    if sender.get("phone"):
        lines.append(sender["phone"])
    if sender.get("postal"):
        lines.append(sender["postal"])
    lines += ["", "Not relevant? Reply \"no\" and I won't write again."]
    return "\n".join(lines)


def build(to: str, subject: str, body: str, sender: dict, in_reply_to: str | None = None,
          references: str | None = None, msg_id: str | None = None) -> EmailMessage:
    """A plain-text email with the sender's footer, ready to send or save as a draft.

    msg_id is reused when a draft that already carries one is sent, so the thread stays one message.
    """
    message = EmailMessage()
    message["To"] = to
    message["From"] = f"{sender['name']} <{sender['address']}>"
    message["Subject"] = subject
    message["Date"] = formatdate(localtime=True)
    message["Message-ID"] = msg_id or make_msgid(domain=sender["address"].rsplit("@", 1)[-1])
    if in_reply_to:
        message["In-Reply-To"] = in_reply_to
        message["References"] = references or in_reply_to
    message.set_content(f"{body.strip()}\n\n{footer(sender)}")
    return message


def message_id(message: EmailMessage) -> str:
    return str(message["Message-ID"] or "")


def send(message: EmailMessage, sender: dict, host: str = "", port: int = 0) -> str:
    """Send now over implicit TLS (465) or STARTTLS (587), whichever the server answers."""
    host = host or smtp_host()
    context = ssl.create_default_context()
    attempts = [(port or 465, True)] if port else [(465, True), (587, False)]
    last: Exception | None = None
    for try_port, implicit in attempts:
        try:
            if implicit:
                with smtplib.SMTP_SSL(host, try_port, timeout=30, context=context) as server:
                    server.login(sender["address"], password(sender))
                    server.send_message(message)
            else:
                with smtplib.SMTP(host, try_port, timeout=30) as server:
                    server.starttls(context=context)
                    server.login(sender["address"], password(sender))
                    server.send_message(message)
            return message_id(message)
        except (smtplib.SMTPAuthenticationError, smtplib.SMTPSenderRefused, smtplib.SMTPRecipientsRefused):
            raise
        except (OSError, smtplib.SMTPException) as error:
            last = error
    raise MailError(f"Could not send through {host}: {last}")


def drafts_folder(box: imaplib.IMAP4_SSL) -> str:
    """The folder Gmail marks as drafts, found by its flag rather than by its localised name."""
    status, folders = box.list()
    if status != "OK":
        raise MailError("Could not list IMAP folders")
    for line in folders or []:
        text = line.decode("utf-8", errors="replace") if isinstance(line, bytes) else str(line)
        if "\\Drafts" in text:
            name = text.split(' "/" ')[-1] if ' "/" ' in text else text.split(" ")[-1]
            return name.strip('"')
    return "[Gmail]/Drafts"


def save_draft(message: EmailMessage, sender: dict, host: str = "", port: int = 0) -> str:
    """Put the email in Gmail's Drafts folder. Nothing is sent. Returns the Message-ID."""
    box = imaplib.IMAP4_SSL(host or imap_host(), port or 993, ssl_context=ssl.create_default_context())
    try:
        box.login(sender["address"], password(sender))
        folder = drafts_folder(box)
        status, _ = box.append(folder, "\\Draft", imaplib.Time2Internaldate(time.time()), message.as_bytes())
        if status != "OK":
            raise MailError(f"Gmail refused the draft in {folder}: {status}")
    finally:
        try:
            box.logout()
        except Exception:
            pass
    return message_id(message)


def replies(sender: dict, addresses: list[str], host: str = "") -> dict[str, str]:
    """For each address, the newest message it sent us in the inbox (empty when none).

    Only reads headers plus a short body excerpt, and only for addresses already in the ledger.
    """
    box = imaplib.IMAP4_SSL(host or imap_host(), 993, ssl_context=ssl.create_default_context())
    found: dict[str, str] = {}
    try:
        box.login(sender["address"], password(sender))
        box.select("INBOX", readonly=True)
        for address in addresses:
            status, ids = box.search(None, "FROM", f'"{address}"')
            if status != "OK" or not ids or not ids[0].split():
                continue
            newest = ids[0].split()[-1]
            status, parts = box.fetch(newest, "(BODY.PEEK[HEADER.FIELDS (SUBJECT DATE)] BODY.PEEK[TEXT])")
            if status != "OK":
                continue
            raw = b" ".join(part[1] for part in parts if isinstance(part, tuple))
            found[address] = raw.decode("utf-8", errors="replace")[:2000]
    finally:
        try:
            box.logout()
        except Exception:
            pass
    return found


OPTOUT = ("unsubscribe", "remove me", "stop emailing", "take me off", "not interested", "no thanks", "no thank you")


def opted_out(text: str) -> bool:
    lowered = (text or "").lower()
    return any(phrase in lowered for phrase in OPTOUT)
