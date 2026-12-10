"""One mail interface, three ways to reach it.

- Microsoft (outlook.com, hotmail.com, live.com, and Microsoft 365): Graph plus a device-code
  login. Outlook.com killed SMTP basic auth in September 2024, so an app password cannot work.
- Gmail: SMTP and IMAP with an app password, which Google still supports.
- Anything else: SMTP and IMAP from SMTP_HOST / IMAP_HOST and a password, for a domain or a relay
  that still allows it.

The CLI only talks to this module, so the provider is a setting rather than a fork.
"""
from __future__ import annotations

from . import config, gmail, microsoft

MICROSOFT_DOMAINS = ("outlook.com", "hotmail.com", "live.com", "msn.com", "outlook.co.uk", "hotmail.co.uk")
GMAIL_DOMAINS = ("gmail.com", "googlemail.com")


class MailError(RuntimeError):
    pass


def provider(sender: dict) -> str:
    forced = config.get("MAIL_PROVIDER").lower()
    if forced in ("microsoft", "gmail", "smtp"):
        return forced
    domain = sender["address"].rsplit("@", 1)[-1].lower()
    if domain in MICROSOFT_DOMAINS or domain.endswith(".onmicrosoft.com"):
        return "microsoft"
    if domain in GMAIL_DOMAINS:
        return "gmail"
    return "smtp"


def body_with_footer(body: str, sender: dict) -> str:
    return f"{body.strip()}\n\n{gmail.footer(sender)}"


def save_draft(to: str, subject: str, body: str, sender: dict) -> str:
    """Write it where the user can read it before it goes anywhere. Returns the id to send later."""
    text = body_with_footer(body, sender)
    if provider(sender) == "microsoft":
        return microsoft.create_draft(to, subject, text, config.ms_client_id())
    message = gmail.build(to, subject, body, sender)
    gmail.save_draft(message, sender)
    return gmail.message_id(message)


def send(to: str, subject: str, body: str, sender: dict) -> str:
    """Send now. Returns the id used for a follow-up in the same thread."""
    text = body_with_footer(body, sender)
    if provider(sender) == "microsoft":
        return microsoft.send_now(to, subject, text, config.ms_client_id())
    message = gmail.build(to, subject, body, sender)
    gmail.send(message, sender)
    return gmail.message_id(message)


def followup(prior_id: str, to: str, subject: str, body: str, sender: dict, send_it: bool = False) -> str:
    """A reply under the original message, in the same thread."""
    text = body_with_footer(body, sender)
    if provider(sender) == "microsoft":
        return microsoft.reply_draft(prior_id, text, config.ms_client_id(), send=send_it)
    message = gmail.build(to, subject, body, sender, in_reply_to=prior_id)
    if send_it:
        gmail.send(message, sender)
    else:
        gmail.save_draft(message, sender)
    return gmail.message_id(message)


def replies(sender: dict, addresses: list[str]) -> dict[str, str]:
    if provider(sender) == "microsoft":
        return microsoft.inbox_from(addresses, config.ms_client_id())
    return gmail.replies(sender, addresses)


def opted_out(text: str) -> bool:
    return gmail.opted_out(text)


def check(sender: dict) -> str:
    """One line for doctor: which provider, and whether it answers."""
    kind = provider(sender)
    if kind == "microsoft":
        return f"microsoft as {microsoft.whoami(config.ms_client_id())}"
    return f"{kind} login"
