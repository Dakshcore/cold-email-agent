"""Prospect ledger for the cold email agent.

Keeps one CSV row per prospect so nobody is emailed twice, a suppression
list of people and domains that must never be contacted, and a daily cap
on new drafts.

Usage (run from the repo root):
    python tools/ledger.py add --campaign fintech-founders < prospects.json
    python tools/ledger.py check someone@example.com
    python tools/ledger.py status someone@example.com drafted --draft-url URL
    python tools/ledger.py suppress someone@example.com   (or a bare domain)
    python tools/ledger.py remaining
    python tools/ledger.py list --campaign fintech-founders --status found
    python tools/ledger.py stats
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from datetime import date, datetime
from pathlib import Path

DATA_DIR = Path(os.environ.get("COLD_EMAIL_DATA", Path(__file__).resolve().parent.parent / "data"))
DAILY_CAP = int(os.environ.get("COLD_EMAIL_DAILY_CAP", "20"))

FIELDS = [
    "email", "name", "title", "company", "domain", "linkedin_url", "website",
    "campaign", "email_verified", "hook", "hook_source",
    "status", "draft_url", "added_at", "updated_at",
    # Added for the personal tool: the thread a follow-up answers, and the evidence trail.
    "message_id", "subject", "sent_at", "replied_at", "followups", "score", "why",
]
STATUSES = {"found", "drafted", "sent", "replied", "bounced", "skipped"}


def _ledger_path() -> Path:
    return DATA_DIR / "ledger.csv"


def _suppress_path() -> Path:
    return DATA_DIR / "suppress.txt"


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def norm(email: str) -> str:
    return email.strip().lower()


def load() -> list[dict]:
    path = _ledger_path()
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def save(rows: list[dict]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with _ledger_path().open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        writer.writeheader()
        for row in rows:
            writer.writerow({k: row.get(k, "") for k in FIELDS})


def load_suppressed() -> set[str]:
    path = _suppress_path()
    if not path.exists():
        return set()
    lines = path.read_text(encoding="utf-8").splitlines()
    return {norm(x) for x in lines if x.strip() and not x.startswith("#")}


def is_suppressed(email: str, suppressed: set[str] | None = None) -> bool:
    suppressed = load_suppressed() if suppressed is None else suppressed
    email = norm(email)
    domain = email.rsplit("@", 1)[-1]
    return email in suppressed or domain in suppressed


def suppress(entry: str) -> None:
    entry = norm(entry)
    current = load_suppressed()
    if entry in current:
        return
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with _suppress_path().open("a", encoding="utf-8") as f:
        f.write(entry + "\n")


def check(email: str) -> dict:
    """Say whether this address may be contacted, and why not if it may not."""
    email = norm(email)
    if "@" not in email:
        return {"email": email, "ok": False, "reason": "not an email address"}
    if is_suppressed(email):
        return {"email": email, "ok": False, "reason": "suppressed"}
    for row in load():
        if row["email"] == email:
            return {"email": email, "ok": False, "reason": f"already in ledger ({row['status']})"}
    return {"email": email, "ok": True, "reason": ""}


def add(prospects: list[dict], campaign: str) -> dict:
    rows = load()
    known = {r["email"] for r in rows}
    suppressed = load_suppressed()
    added, skipped = [], []
    for p in prospects:
        email = norm(p.get("email", ""))
        if "@" not in email:
            skipped.append({"email": email, "reason": "no email"})
        elif is_suppressed(email, suppressed):
            skipped.append({"email": email, "reason": "suppressed"})
        elif email in known:
            skipped.append({"email": email, "reason": "duplicate"})
        else:
            row = {k: str(p.get(k, "")).strip() for k in FIELDS}
            row.update(email=email, campaign=campaign, status="found",
                       domain=row["domain"] or email.rsplit("@", 1)[-1],
                       draft_url="", added_at=_now(), updated_at=_now())
            rows.append(row)
            known.add(email)
            added.append(email)
    save(rows)
    return {"added": added, "skipped": skipped}


def set_status(email: str, status: str, draft_url: str = "") -> dict:
    if status not in STATUSES:
        raise ValueError(f"status must be one of {sorted(STATUSES)}")
    email = norm(email)
    rows = load()
    for row in rows:
        if row["email"] == email:
            row["status"] = status
            row["updated_at"] = _now()
            if draft_url:
                row["draft_url"] = draft_url
            save(rows)
            if status == "bounced":
                suppress(email)
            return row
    raise KeyError(f"{email} is not in the ledger")


def update(email: str, **fields) -> dict:
    """Set any columns on one row (message id, subject, sent time, score...). Unknown names raise."""
    unknown = set(fields) - set(FIELDS) - {"email"}
    if unknown:
        raise ValueError(f"unknown ledger fields: {sorted(unknown)}")
    if "status" in fields and fields["status"] not in STATUSES:
        raise ValueError(f"status must be one of {sorted(STATUSES)}")
    email = norm(email)
    rows = load()
    for row in rows:
        if row["email"] == email:
            for key, value in fields.items():
                row[key] = "" if value is None else str(value)
            row["updated_at"] = _now()
            save(rows)
            return row
    raise KeyError(f"{email} is not in the ledger")


def drafted_today(today: date | None = None) -> int:
    today = today or date.today()
    return sum(
        1 for r in load()
        if r["status"] in {"drafted", "sent", "replied", "bounced"}
        and r["updated_at"][:10] == today.isoformat()
    )


def remaining_today() -> int:
    return max(0, DAILY_CAP - drafted_today())


def stats() -> dict:
    out: dict[str, dict[str, int]] = {}
    for r in load():
        out.setdefault(r["campaign"], {}).setdefault(r["status"], 0)
        out[r["campaign"]][r["status"]] += 1
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Prospect ledger")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("add", help="add prospects from a JSON list on stdin or --file")
    p.add_argument("--campaign", required=True)
    p.add_argument("--file")

    p = sub.add_parser("check", help="may this address be contacted?")
    p.add_argument("email")

    p = sub.add_parser("status", help="update a prospect's status")
    p.add_argument("email")
    p.add_argument("status", choices=sorted(STATUSES))
    p.add_argument("--draft-url", default="")

    p = sub.add_parser("suppress", help="never contact this address or domain")
    p.add_argument("entry")

    sub.add_parser("remaining", help="drafts left under today's cap")

    p = sub.add_parser("list", help="list prospects")
    p.add_argument("--campaign")
    p.add_argument("--status", choices=sorted(STATUSES))

    sub.add_parser("stats", help="counts by campaign and status")

    args = parser.parse_args(argv)

    if args.cmd == "add":
        raw = Path(args.file).read_text(encoding="utf-8") if args.file else sys.stdin.read()
        result = add(json.loads(raw), args.campaign)
    elif args.cmd == "check":
        result = check(args.email)
    elif args.cmd == "status":
        try:
            result = set_status(args.email, args.status, args.draft_url)
        except KeyError as exc:
            print(json.dumps({"error": exc.args[0]}))
            return 1
    elif args.cmd == "suppress":
        suppress(args.entry)
        result = {"suppressed": norm(args.entry)}
    elif args.cmd == "remaining":
        result = {"cap": DAILY_CAP, "used": drafted_today(), "remaining": remaining_today()}
    elif args.cmd == "list":
        result = [
            r for r in load()
            if (not args.campaign or r["campaign"] == args.campaign)
            and (not args.status or r["status"] == args.status)
        ]
    else:
        result = stats()

    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
