"""One place to import the repo's draft linter, so the CLI and the Claude Code skill cannot drift apart.

`tools/lint_email.py` is the single source of truth for what makes an email read as automated. The
platform half had no such gate and its model output went out unchecked; this module exists so that
never happens again.
"""
from __future__ import annotations

import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parent.parent / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import lint_email  # noqa: E402  (path set above)

BANNED: list[str] = lint_email.BANNED
MIN_WORDS: int = lint_email.MIN_WORDS
MAX_WORDS: int = lint_email.MAX_WORDS
MAX_SUBJECT_WORDS: int = lint_email.MAX_SUBJECT_WORDS


def lint(text: str) -> dict:
    return lint_email.lint(text)


def as_text(subject: str, body: str) -> str:
    """The draft file format the linter reads."""
    return f"Subject: {subject}\n\n{body.strip()}\n"


def parse(text: str) -> tuple[str, str]:
    """(subject, body) from a draft file. Same parser the linter uses."""
    return lint_email.parse(text)
