"""Microsoft 365 and Outlook.com, over Microsoft Graph with the device-code flow.

Outlook.com stopped accepting a plain password (and app passwords) for SMTP on 16 September 2024:
`5.7.139 Authentication unsuccessful, basic authentication is disabled`. So there is no app password
to ask for. Graph with a delegated token is the supported path, and it also gives drafts and inbox
reads without IMAP.

One manual step exists and cannot be automated: the app registration that issues the client id.
It is free, takes about three minutes, and lives in the user's own Azure tenant.
"""
from __future__ import annotations

import json
import os
import stat
import time
from pathlib import Path

from . import config

GRAPH = "https://graph.microsoft.com/v1.0"
AUTHORITY = "https://login.microsoftonline.com/common/oauth2/v2.0"
SCOPES = "https://graph.microsoft.com/Mail.Send https://graph.microsoft.com/Mail.ReadWrite offline_access"
TOKENS = config.ROOT / ".tokens.json"


class GraphError(RuntimeError):
    pass


def httpx_client():
    import httpx

    return httpx.Client(timeout=30)


# ---------------------------------------------------------------- tokens

def load_tokens() -> dict:
    return json.loads(TOKENS.read_text(encoding="utf-8")) if TOKENS.exists() else {}


def save_tokens(tokens: dict) -> None:
    TOKENS.write_text(json.dumps(tokens, indent=2), encoding="utf-8")
    os.chmod(TOKENS, stat.S_IRUSR | stat.S_IWUSR)


def token(client_id: str, force_refresh: bool = False) -> str:
    """A live access token: cached while fresh, refreshed otherwise. Raises when there is no login."""
    tokens = load_tokens()
    if tokens.get("client_id") not in (None, client_id):
        tokens = {}
    if tokens.get("access_token") and not force_refresh and tokens.get("expires_at", 0) > time.time() + 60:
        return tokens["access_token"]
    if not tokens.get("refresh_token"):
        raise GraphError("Not signed in. Run: outreach login")
    with httpx_client() as client:
        response = client.post(f"{AUTHORITY}/token", data={
            "client_id": client_id, "grant_type": "refresh_token",
            "refresh_token": tokens["refresh_token"], "scope": SCOPES})
    data = response.json()
    if response.status_code != 200:
        raise GraphError(f"Token refresh failed: {data.get('error_description') or data}")
    tokens.update(access_token=data["access_token"], refresh_token=data.get("refresh_token", tokens["refresh_token"]),
                  expires_at=time.time() + int(data.get("expires_in", 3600)), client_id=client_id)
    save_tokens(tokens)
    return tokens["access_token"]


def login(client_id: str, sleep=time.sleep, out=print) -> dict:
    """Device-code sign-in. Prints a code and a URL, then waits for the user to approve."""
    with httpx_client() as client:
        start = client.post(f"{AUTHORITY}/devicecode", data={"client_id": client_id, "scope": SCOPES})
        data = start.json()
        if start.status_code != 200:
            raise GraphError(f"Could not start sign-in: {data.get('error_description') or data}")
        out(f"\nOpen {data['verification_uri']} and enter the code: {data['user_code']}\n")
        interval = int(data.get("interval", 5))
        deadline = time.time() + int(data.get("expires_in", 900))
        while time.time() < deadline:
            sleep(interval)
            poll = client.post(f"{AUTHORITY}/token", data={
                "client_id": client_id, "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                "device_code": data["device_code"]})
            body = poll.json()
            if poll.status_code == 200:
                tokens = {"access_token": body["access_token"], "refresh_token": body.get("refresh_token", ""),
                          "expires_at": time.time() + int(body.get("expires_in", 3600)), "client_id": client_id}
                save_tokens(tokens)
                return tokens
            if body.get("error") == "authorization_pending":
                continue
            if body.get("error") == "slow_down":
                interval += 5
                continue
            raise GraphError(body.get("error_description") or body.get("error") or "sign-in failed")
    raise GraphError("The sign-in code expired. Run: outreach login")


def bearer(client_id: str) -> dict:
    return {"Authorization": f"Bearer {token(client_id)}"}


# ---------------------------------------------------------------- messages

def message_payload(to: str, subject: str, text: str) -> dict:
    """The Graph shape for one plain-text email. Pure function, so it can be tested."""
    return {"subject": subject,
            "body": {"contentType": "text", "content": text},
            "toRecipients": [{"emailAddress": {"address": to}}]}


def create_draft(to: str, subject: str, text: str, client_id: str) -> str:
    """Save a draft and return its Graph id."""
    with httpx_client() as client:
        response = client.post(f"{GRAPH}/me/messages", headers=bearer(client_id), json=message_payload(to, subject, text))
    if response.status_code not in (200, 201):
        raise GraphError(f"Could not save the draft: {response.text[:300]}")
    return response.json()["id"]


def send_draft(draft_id: str, client_id: str) -> None:
    with httpx_client() as client:
        response = client.post(f"{GRAPH}/me/messages/{draft_id}/send", headers=bearer(client_id))
    if response.status_code not in (200, 202):
        raise GraphError(f"Could not send: {response.text[:300]}")


def send_now(to: str, subject: str, text: str, client_id: str) -> str:
    """Create then send, so the caller keeps the id for a follow-up in the same thread."""
    draft_id = create_draft(to, subject, text, client_id)
    send_draft(draft_id, client_id)
    return draft_id


def reply_draft(prior_id: str, text: str, client_id: str, send: bool = False) -> str:
    """A reply under the original message. Graph keeps the thread; we only replace the body."""
    with httpx_client() as client:
        created = client.post(f"{GRAPH}/me/messages/{prior_id}/createReply", headers=bearer(client_id))
        if created.status_code not in (200, 201):
            raise GraphError(f"Could not reply to {prior_id}: {created.text[:300]}")
        draft_id = created.json()["id"]
        patched = client.patch(f"{GRAPH}/me/messages/{draft_id}", headers=bearer(client_id),
                               json={"body": {"contentType": "text", "content": text}})
        if patched.status_code not in (200, 201):
            raise GraphError(f"Could not write the reply: {patched.text[:300]}")
    if send:
        send_draft(draft_id, client_id)
    return draft_id


def inbox_from(addresses: list[str], client_id: str) -> dict[str, str]:
    """For each address, a short preview of its newest message in the inbox (empty when none)."""
    out: dict[str, str] = {}
    with httpx_client() as client:
        for address in addresses:
            response = client.get(f"{GRAPH}/me/mailFolders/inbox/messages", headers=bearer(client_id), params={
                "$filter": f"from/emailAddress/address eq '{address}'",
                "$top": 1, "$select": "subject,bodyPreview,receivedDateTime"})
            if response.status_code != 200:
                continue
            items = response.json().get("value") or []
            if items:
                item = items[0]
                out[address] = f"{item.get('subject', '')}\n{item.get('bodyPreview', '')}"
    return out


def whoami(client_id: str) -> str:
    with httpx_client() as client:
        response = client.get(f"{GRAPH}/me", headers=bearer(client_id), params={"$select": "mail,userPrincipalName"})
    if response.status_code != 200:
        raise GraphError(f"Graph rejected the token: {response.text[:300]}")
    data = response.json()
    return data.get("mail") or data.get("userPrincipalName") or "unknown"
