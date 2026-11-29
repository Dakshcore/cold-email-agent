"""Check a drafted cold email for the things that make it read as automated.

The draft is a text file whose first line is "Subject: ..." followed by a
blank line and the body.

    python tools/lint_email.py campaigns/<name>/drafts/<file>.txt

Prints JSON. Exit code 1 means there is at least one error and the draft
must be rewritten before it goes to Gmail. Warnings are advice.
"""

from __future__ import annotations

import glob
import json
import re
import sys
from pathlib import Path

MIN_WORDS = 40
MAX_WORDS = 130
MAX_SUBJECT_WORDS = 7

# Stock phrases that mark an email as templated or machine written.
BANNED = [
    "i hope this email finds you well", "i hope this finds you well",
    "i hope you're doing well", "i hope you are doing well",
    "i came across your profile", "i stumbled upon", "i wanted to reach out",
    "i am reaching out", "i'm reaching out", "my name is",
    "allow me to introduce", "quick question", "pick your brain",
    "touch base", "circle back", "synergy", "synergies", "leverage",
    "delve", "game-changer", "game changer", "cutting-edge", "seamless",
    "revolutionize", "revolutionise", "unlock", "elevate", "empower",
    "in today's", "fast-paced", "ever-evolving", "passionate about",
    "thrilled", "i was impressed by", "truly inspiring", "testament to",
    "esteemed", "at your earliest convenience", "don't hesitate",
    "do not hesitate", "looking forward to hearing from you",
    "thank you for your time and consideration", "valuable insights",
    "i would love to", "moreover", "furthermore", "additionally",
]

PLACEHOLDER = re.compile(r"\[[^\]]*\]|\{\{[^}]*\}\}|<[A-Z_ ]{3,}>|\bXXX\b|\bTODO\b|\bTBD\b")
MARKDOWN = re.compile(r"(\*\*|__|^#{1,6}\s|^\s*[-*]\s)", re.MULTILINE)
EMOJI = re.compile("[\U0001F300-\U0001FAFF☀-➿]")


def parse(text: str) -> tuple[str, str]:
    lines = text.strip().splitlines()
    if not lines or not lines[0].lower().startswith("subject:"):
        return "", text.strip()
    return lines[0].split(":", 1)[1].strip(), "\n".join(lines[1:]).strip()


def lint(text: str) -> dict:
    subject, body = parse(text)
    errors: list[str] = []
    warnings: list[str] = []
    lower = body.lower()
    words = re.findall(r"[A-Za-z0-9']+", body)

    if not subject:
        errors.append("missing 'Subject:' line")
    else:
        if len(subject.split()) > MAX_SUBJECT_WORDS:
            errors.append(f"subject is {len(subject.split())} words; keep it to {MAX_SUBJECT_WORDS} or fewer")
        if re.match(r"(re|fwd?):", subject.lower()):
            errors.append("subject fakes a reply or forward")
        if subject.isupper() or "!" in subject:
            errors.append("subject shouts (capitals or exclamation mark)")
        if PLACEHOLDER.search(subject):
            errors.append("subject has an unfilled placeholder")

    if len(words) < MIN_WORDS:
        errors.append(f"body is {len(words)} words; minimum is {MIN_WORDS}")
    if len(words) > MAX_WORDS:
        errors.append(f"body is {len(words)} words; maximum is {MAX_WORDS}")

    for phrase in BANNED:
        if re.search(r"(?<![a-z])" + re.escape(phrase) + r"(?![a-z])", lower):
            errors.append(f"stock phrase: '{phrase}'")

    if PLACEHOLDER.search(body):
        errors.append("body has an unfilled placeholder")
    if "—" in text or "–" in text:
        errors.append("contains an em or en dash; use a comma or full stop")
    if MARKDOWN.search(body):
        errors.append("contains markdown or bullet formatting; email must be plain prose")
    if EMOJI.search(text):
        errors.append("contains an emoji")

    questions = body.count("?")
    if questions == 0:
        errors.append("no question; the email needs one clear ask")
    elif questions > 2:
        warnings.append(f"{questions} questions; one ask works best")

    if body.count("!") > 1:
        warnings.append("more than one exclamation mark")
    if len(re.findall(r"https?://", body)) > 1:
        warnings.append("more than one link; links raise spam scores")

    sentences = [s for s in re.split(r"(?<=[.?!])\s+", body) if s.strip()]
    starts_i = sum(1 for s in sentences if re.match(r"I\b", s.strip()))
    if sentences and starts_i / len(sentences) > 0.5:
        warnings.append("over half the sentences start with 'I'; make it more about them")
    long_sentences = [s for s in sentences if len(s.split()) > 28]
    if long_sentences:
        warnings.append(f"{len(long_sentences)} sentence(s) over 28 words")

    return {
        "ok": not errors,
        "words": len(words),
        "subject": subject,
        "errors": errors,
        "warnings": warnings,
    }


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        print("usage: python tools/lint_email.py <draft.txt> [more.txt ...]")
        return 2
    # Windows shells do not expand wildcards, so do it here.
    names = [m for a in argv for m in (sorted(glob.glob(a)) or [a])]
    failed = False
    report = {}
    for name in names:
        result = lint(Path(name).read_text(encoding="utf-8"))
        report[name] = result
        failed = failed or not result["ok"]
    print(json.dumps(report, indent=2))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
