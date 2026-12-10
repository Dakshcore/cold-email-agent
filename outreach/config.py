"""Configuration for the personal outreach tool.

Everything comes from the environment or the repo's .env. Nothing has a silent fallback: a missing
key raises with the name to set, because the alternative is a run that quietly sends worse email.
"""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROFILE = ROOT / "profile" / "me.md"
CAMPAIGNS = ROOT / "campaigns"

# Model ids, read from GET /v1/models on 2026-12-10. They move: a retired id 404s, and this
# repo already shipped one guess. If doctor reports a 404, list the models and update these two lines.
DEFAULT_MODEL = "claude-sonnet-5-5"
DEFAULT_CHECK_MODEL = "claude-haiku-5-5"


class ConfigError(RuntimeError):
    """Something required is missing or unfilled. The message says what to do about it."""


def load_env(path: Path | None = None) -> None:
    """Read KEY=VALUE lines from .env without overwriting anything already set."""
    path = path or ROOT / ".env"
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def get(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def require(name: str, hint: str = "") -> str:
    value = get(name)
    if not value:
        raise ConfigError(f"Set {name} in .env{(': ' + hint) if hint else ''}")
    return value


def sender() -> dict:
    """Who the email is from. The display name is not optional: a bare address reads as bulk mail."""
    return {
        "name": require("SENDER_NAME", "your real first and last name"),
        "address": get("SENDER_EMAIL") or require("GMAIL_ADDRESS", "the account you send from"),
        "app_password": get("GMAIL_APP_PASSWORD") or get("SMTP_PASSWORD"),
        "phone": get("SENDER_PHONE"),
        "link": get("SENDER_LINK"),
        "postal": get("SENDER_POSTAL"),
    }


def ms_client_id() -> str:
    return require("MS_CLIENT_ID", "the Application (client) ID of your Azure app registration")


def model() -> str:
    return get("ANTHROPIC_MODEL") or DEFAULT_MODEL


def check_model() -> str:
    return get("ANTHROPIC_CHECK_MODEL") or DEFAULT_CHECK_MODEL


def anthropic_key() -> str:
    return require("ANTHROPIC_API_KEY", "an Anthropic API key")


def hunter_key() -> str:
    return get("HUNTER_API_KEY")


def campaign_dir(slug: str) -> Path:
    return CAMPAIGNS / slug


def brief_text(slug: str) -> str:
    path = campaign_dir(slug) / "brief.md"
    if not path.exists():
        raise ConfigError(f"No brief at {path}. Run: outreach init --slug {slug}")
    text = path.read_text(encoding="utf-8")
    if "TODO" in text:
        raise ConfigError(f"{path} still has TODO lines. A brief with TODOs produces a generic email.")
    return text


def profile_text() -> str:
    if not PROFILE.exists():
        raise ConfigError(f"No sender profile at {PROFILE}")
    text = PROFILE.read_text(encoding="utf-8")
    if "TODO" in text:
        raise ConfigError(f"{PROFILE} still has TODO lines. Fill it in before drafting: the writer may only use facts from it.")
    return text
