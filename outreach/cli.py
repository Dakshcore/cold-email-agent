"""outreach — find ten good people, write ten good emails, put them in your Gmail.

    outreach init   --slug ai-pricing          # scaffold the brief
    outreach add    --slug ai-pricing --csv people.csv
    outreach find   --slug ai-pricing --companies companies.txt --top 10
    outreach draft  --slug ai-pricing          # writes, checks, saves Gmail drafts
    outreach lint   --slug ai-pricing          # re-checks every draft file
    outreach send   --slug ai-pricing --yes    # only when you mean it
    outreach followup --slug ai-pricing --after 4
    outreach sync   --slug ai-pricing          # who replied, who said no
    outreach status --slug ai-pricing
    outreach doctor                            # keys, Gmail login, model ids

Nothing is sent without `send --yes`. A draft that fails the linter or the claim check is never saved.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import config, gmail, mail, microsoft, people, rank, research, write
from . import linting  # noqa: F401  (puts tools/ on sys.path)

import ledger  # noqa: E402  (resolved by the line above)


def out(line: str = "") -> None:
    print(line, flush=True)


# ---------------------------------------------------------------- campaign files

def cache_file(slug: str) -> Path:
    return config.campaign_dir(slug) / "people.json"


def load_cache(slug: str) -> dict:
    path = cache_file(slug)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def save_cache(slug: str, cache: dict) -> None:
    path = cache_file(slug)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cache, indent=2, ensure_ascii=False), encoding="utf-8")


def draft_path(slug: str, email: str) -> Path:
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", email)
    return config.campaign_dir(slug) / "drafts" / f"{safe}.txt"


def person_from(row: dict) -> dict:
    return {"email": row["email"], "name": row.get("name", ""), "title": row.get("title", ""),
            "company": row.get("company", ""), "domain": row.get("domain", ""), "website": row.get("website", ""),
            "profile_url": row.get("linkedin_url", ""), "note": row.get("hook", ""),
            "note_url": row.get("hook_source", "")}


def rows_for(slug: str, statuses: set[str]) -> list[dict]:
    return [row for row in ledger.load() if row.get("campaign") == slug and row.get("status") in statuses]


def find_row(email: str) -> dict | None:
    return next((row for row in ledger.load() if row["email"] == ledger.norm(email)), None)


# ---------------------------------------------------------------- commands

def cmd_init(args) -> int:
    target = config.campaign_dir(args.slug)
    if target.exists() and not args.force:
        out(f"{target} already exists. Use --force to replace the brief.")
        return 1
    target.mkdir(parents=True, exist_ok=True)
    template = config.CAMPAIGNS / "_template" / "brief.md"
    brief = target / "brief.md"
    if not brief.exists() or args.force:
        brief.write_text(template.read_text(encoding="utf-8").replace("<slug>", args.slug), encoding="utf-8")
    (target / "drafts").mkdir(exist_ok=True)
    out(f"Created {brief}")
    out(f"Fill in every line of the brief, and {config.PROFILE}, then run: outreach find --slug {args.slug}")
    return 0


def cmd_add(args) -> int:
    config.brief_text(args.slug)
    found = people.from_csv(Path(args.csv))
    if not found:
        out("No usable rows: the CSV needs an email column.")
        return 1
    if args.rank:
        found = rank.rank(config.brief_text(args.slug), found, top=len(found))
    result = ledger.add(found, args.slug)
    cache = load_cache(args.slug)
    for person in found:
        if person["email"] in result["added"]:
            cache[person["email"]] = {"score": person.get("score", ""), "why": person.get("why", "")}
    save_cache(args.slug, cache)
    out(f"Added {len(result['added'])}, skipped {len(result['skipped'])}.")
    for skip in result["skipped"][:10]:
        out(f"  skipped {skip['email']}: {skip['reason']}")
    return 0


def cmd_find(args) -> int:
    brief = config.brief_text(args.slug)
    source = args.companies
    domains = ([line.strip() for line in Path(source).read_text(encoding="utf-8").splitlines()] if Path(source).exists()
               else [d.strip() for d in source.split(",")])
    domains = [re.sub(r"^https?://", "", d).split("/")[0] for d in domains if d.strip()]
    if not domains:
        out("No companies given.")
        return 1
    candidates: dict[str, dict] = {}
    for domain in domains:
        out(f"Reading {domain} ...")
        found = people.discover(domain, max_people=args.per_company)
        if args.hunter and config.hunter_key():
            found += people.from_hunter(domain, config.hunter_key(), limit=args.per_company)
        for person in found:
            if not ledger.is_suppressed(person["email"]):
                candidates.setdefault(person["email"], person)
    out(f"{len(candidates)} addresses found on {len(domains)} site(s).")
    ranked = rank.rank(brief, list(candidates.values()), top=args.top)
    result = ledger.add(ranked, args.slug)
    cache = load_cache(args.slug)
    for person in ranked:
        if person["email"] in result["added"]:
            cache[person["email"]] = {"score": person.get("score"), "why": person.get("why")}
    save_cache(args.slug, cache)
    out("")
    for person in ranked:
        mark = "+" if person["email"] in result["added"] else "="
        out(f" {mark} {person['score']:>4.1f}  {person.get('name') or '?':22.22} {person.get('title') or '?':24.24} {person['email']}")
        out(f"        {person.get('why') or ''}")
    out("")
    out(f"Added {len(result['added'])} to the ledger ({len(result['skipped'])} already there or suppressed).")
    return 0


def _write_one(slug: str, row: dict, cache: dict, brief: str, profile: str, kind: str = "first") -> dict:
    person = person_from(row)
    entry = cache.setdefault(row["email"], {})
    if "facts" not in entry:
        entry["facts"] = research.facts_for(person)
    prior = ""
    if kind == "followup":
        first = draft_path(slug, row["email"])
        if not first.exists():
            raise write.WriteError(f"No first draft on disk for {row['email']}")
        person["first_subject"], prior = linting.parse(first.read_text(encoding="utf-8"))
    email = write.draft(person, entry["facts"], profile, brief, kind=kind, prior=prior)
    path = draft_path(slug, row["email"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(email["text"], encoding="utf-8")
    entry.update(subject=email["subject"], why=email["why"], evidence=email["evidence"],
                 evidence_url=email["evidence_url"], removed=email["removed"])
    return email


def cmd_draft(args) -> int:
    brief, profile = config.brief_text(args.slug), config.profile_text()
    sender = config.sender()
    config.anthropic_key()
    rows = [find_row(args.email)] if args.email else rows_for(args.slug, {"found"})
    rows = [row for row in rows if row]
    if args.limit:
        rows = rows[: args.limit]
    if not rows:
        out("Nothing to draft: no lead with status 'found'. Use find or add first.")
        return 1
    cache = load_cache(args.slug)
    made = 0
    for row in rows:
        try:
            email = _write_one(args.slug, row, cache, brief, profile)
        except (write.WriteError, config.ConfigError) as error:
            out(f"  x {row['email']}: {error}")
            continue
        msg_id = "" if args.no_gmail else mail.save_draft(row["email"], email["subject"], email["body"], sender)
        ledger.update(row["email"], status="drafted", subject=email["subject"], message_id=msg_id,
                      draft_url=(f"{mail.provider(sender)}:drafts" if not args.no_gmail else str(draft_path(args.slug, row["email"]))))
        made += 1
        out(f"  + {row['email']}  {email['lint']['words']} words  \"{email['subject']}\"")
        out(f"    {email['why'] or ''}")
    save_cache(args.slug, cache)
    out("")
    out(f"{made} draft(s) written{'' if args.no_gmail else ' into Gmail Drafts'}. Nothing was sent.")
    return 0 if made else 1


def _deliver(slug: str, rows: list[dict], sender: dict, in_thread: bool) -> int:
    sent = 0
    for row in rows:
        path = draft_path(slug, row["email"])
        if not path.exists():
            out(f"  x {row['email']}: no draft file")
            continue
        subject, body = linting.parse(path.read_text(encoding="utf-8"))
        if in_thread and row.get("message_id"):
            msg_id = mail.followup(row["message_id"], row["email"], subject, body, sender, send_it=True)
        else:
            msg_id = mail.send(row["email"], subject, body, sender)
        ledger.update(row["email"], status="sent", sent_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                      subject=subject, message_id=msg_id)
        sent += 1
        out(f"  sent {row['email']}  \"{subject}\"")
    return sent


def cmd_send(args) -> int:
    sender = config.sender()
    statuses = {"drafted"} if not args.fresh else {"found"}
    rows = rows_for(args.slug, statuses)
    if args.limit:
        rows = rows[: args.limit]
    if not rows:
        out(f"Nothing with status {sorted(statuses)}. Use draft, or send --fresh to write and send in one step.")
        return 1
    if not args.yes:
        out(f"Would send {len(rows)}:")
        for row in rows:
            out(f"  {row['email']}  \"{row.get('subject') or '(no subject yet)'}\"")
        out("")
        out("Add --yes to send.")
        return 0
    if args.fresh:
        brief, profile = config.brief_text(args.slug), config.profile_text()
        cache = load_cache(args.slug)
        kept = []
        for row in rows:
            try:
                _write_one(args.slug, row, cache, brief, profile)
                kept.append(row)
            except write.WriteError as error:
                out(f"  x {row['email']}: {error}")
        save_cache(args.slug, cache)
        rows = kept
    sent = _deliver(args.slug, rows, sender, in_thread=not args.fresh)
    out(f"{sent} sent.")
    return 0 if sent else 1


def cmd_followup(args) -> int:
    brief, profile = config.brief_text(args.slug), config.profile_text()
    sender = config.sender()
    cutoff = datetime.now(timezone.utc) - timedelta(days=args.after)
    rows = [row for row in rows_for(args.slug, {"sent"})
            if row.get("followups", "0") in ("", "0") and row.get("sent_at")
            and datetime.fromisoformat(row["sent_at"]) < cutoff]
    if not rows:
        out(f"No sent email older than {args.after} day(s) without a follow-up.")
        return 0
    cache = load_cache(args.slug)
    made = 0
    for row in rows:
        try:
            email = _write_one(args.slug, row, cache, brief, profile, kind="followup")
        except write.WriteError as error:
            out(f"  x {row['email']}: {error}")
            continue
        subject, body = linting.parse(email["text"])
        mail.followup(row.get("message_id", ""), row["email"], subject, body, sender, send_it=args.send)
        if args.send:
            ledger.update(row["email"], followups="1", sent_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
            out(f"  sent follow-up to {row['email']}")
        else:
            ledger.update(row["email"], followups="1")
            out(f"  drafted follow-up for {row['email']}")
        made += 1
    save_cache(args.slug, cache)
    out(f"{made} follow-up(s) {'sent' if args.send else 'drafted'}.")
    return 0 if made else 1


def cmd_lint(args) -> int:
    files = sorted((config.campaign_dir(args.slug) / "drafts").glob("*.txt"))
    if not files:
        out("No draft files yet.")
        return 1
    failed = 0
    for path in files:
        verdict = linting.lint(path.read_text(encoding="utf-8"))
        if not verdict["ok"]:
            failed += 1
            out(f"  x {path.name}: {'; '.join(verdict['errors'])}")
        else:
            out(f"  + {path.name} ({verdict['words']} words)")
    out("")
    out(f"{len(files) - failed}/{len(files)} clean.")
    return 0 if not failed else 1


def cmd_sync(args) -> int:
    sender = config.sender()
    rows = rows_for(args.slug, {"sent", "drafted"})
    if not rows:
        out("Nothing sent yet.")
        return 0
    found = mail.replies(sender, [row["email"] for row in rows])
    for row in rows:
        text = found.get(row["email"])
        if not text:
            continue
        ledger.update(row["email"], status="replied", replied_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
        if mail.opted_out(text):
            ledger.suppress(row["email"])
            out(f"  replied and said no: {row['email']} (suppressed)")
        else:
            out(f"  replied: {row['email']}")
    out(f"{len(found)} of {len(rows)} have answered.")
    return 0


def cmd_login(args) -> int:
    """Device-code sign-in for Microsoft accounts. Prints a code; you approve it in a browser."""
    client_id = config.ms_client_id()
    microsoft.login(client_id, out=out)
    out(f"Signed in as {microsoft.whoami(client_id)}. The token is cached in .tokens.json.")
    return 0


def cmd_status(args) -> int:
    rows = [row for row in ledger.load() if not args.slug or row.get("campaign") == args.slug]
    if not rows:
        out("The ledger is empty.")
        return 0
    counts: dict[str, int] = {}
    for row in rows:
        counts[row.get("status", "?")] = counts.get(row.get("status", "?"), 0) + 1
    out("  ".join(f"{name}={count}" for name, count in sorted(counts.items())))
    for row in rows:
        if args.all or row.get("status") in ("drafted", "sent", "replied"):
            out(f"  {row.get('status', '?'):9} {row['email']:38} {row.get('sent_at', '')[:16]:16} {row.get('subject', '')[:40]}")
    return 0


def cmd_doctor(args) -> int:
    ok = True

    def check(name: str, hint: str, value: str = "") -> bool:
        nonlocal ok
        value = value or config.get(name)
        out(f"  {'ok ' if value else 'MISSING'} {name}{'' if value else ': ' + hint}")
        ok = ok and bool(value)
        return bool(value)

    check("ANTHROPIC_API_KEY", "writing")
    check("SENDER_NAME", "the From display name")
    check("SENDER_EMAIL", "the account you send from")
    out(f"  model: {config.model()} (check: {config.check_model()})")
    if config.get("ANTHROPIC_API_KEY"):
        try:
            write.ask("Reply with the single word: ok", max_tokens=20)
            out("  ok  Anthropic answered")
        except Exception as error:
            out(f"  FAIL Anthropic: {type(error).__name__}: {str(error)[:200]}")
            ok = False

    try:
        sender = config.sender()
        kind = mail.provider(sender)
        out(f"  provider: {kind}")
        if kind == "microsoft":
            check("MS_CLIENT_ID", "your Azure app registration's client id")
            out(f"  ok  signed in as {mail.check(sender)}")
        else:
            check("GMAIL_APP_PASSWORD" if kind == "gmail" else "SMTP_PASSWORD", "an app password or relay password")
            gmail.imaplib.IMAP4_SSL(gmail.imap_host(), 993, ssl_context=gmail.ssl.create_default_context()).login(
                sender["address"], gmail.password(sender))
            out(f"  ok  {kind} login at {gmail.imap_host()}")
    except Exception as error:
        out(f"  FAIL mail: {type(error).__name__}: {str(error)[:200]}")
        ok = False

    try:
        config.profile_text()
        out("  ok  profile/me.md has no TODOs")
    except config.ConfigError as error:
        out(f"  todo {error}")
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    config.load_env()
    parser = argparse.ArgumentParser(prog="outreach", description="Ten good emails, end to end.")
    sub = parser.add_subparsers(dest="command", required=True)

    init = sub.add_parser("init", help="start a campaign and scaffold its brief")
    init.add_argument("--slug", required=True)
    init.add_argument("--force", action="store_true")
    init.set_defaults(func=cmd_init)

    add = sub.add_parser("add", help="import people from a CSV you made")
    add.add_argument("--slug", default="main")
    add.add_argument("--csv", required=True)
    add.add_argument("--rank", action="store_true", help="score them against the brief first")
    add.set_defaults(func=cmd_add)

    find = sub.add_parser("find", help="read company sites, rank people, keep the best N")
    find.add_argument("--slug", default="main")
    find.add_argument("--companies", required=True, help="file with one domain per line, or a comma list")
    find.add_argument("--top", type=int, default=10)
    find.add_argument("--per-company", type=int, default=8)
    find.add_argument("--hunter", action="store_true", help="also use Hunter if HUNTER_API_KEY is set")
    find.set_defaults(func=cmd_find)

    draft = sub.add_parser("draft", help="write and check emails, then save Gmail drafts")
    draft.add_argument("--slug", default="main")
    draft.add_argument("--limit", type=int, default=0)
    draft.add_argument("--email", default="")
    draft.add_argument("--no-gmail", action="store_true", help="write files only")
    draft.set_defaults(func=cmd_draft)

    send = sub.add_parser("send", help="send drafts. Needs --yes")
    send.add_argument("--slug", default="main")
    send.add_argument("--limit", type=int, default=0)
    send.add_argument("--fresh", action="store_true", help="write and send leads not drafted yet")
    send.add_argument("--yes", action="store_true")
    send.set_defaults(func=cmd_send)

    follow = sub.add_parser("followup", help="one follow-up in the same thread")
    follow.add_argument("--slug", default="main")
    follow.add_argument("--after", type=int, default=4, help="days to wait (default 4)")
    follow.add_argument("--send", action="store_true", help="send instead of drafting")
    follow.set_defaults(func=cmd_followup)

    lint = sub.add_parser("lint", help="re-check every draft file")
    lint.add_argument("--slug", default="main")
    lint.set_defaults(func=cmd_lint)

    sync = sub.add_parser("sync", help="mark who replied, suppress who said no")
    sync.add_argument("--slug", default="main")
    sync.set_defaults(func=cmd_sync)

    status = sub.add_parser("status", help="the ledger at a glance")
    status.add_argument("--slug", default="")
    status.add_argument("--all", action="store_true")
    status.set_defaults(func=cmd_status)

    login = sub.add_parser("login", help="sign in to Outlook/Microsoft with a device code")
    login.set_defaults(func=cmd_login)

    doctor = sub.add_parser("doctor", help="check keys, mail login and profile")
    doctor.set_defaults(func=cmd_doctor)

    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except config.ConfigError as error:
        out(f"\n{error}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
