"""Write one email for one person, then check it twice before it is allowed to exist.

Two gates, both fail closed:
1. Claim check: a second, cheaper model lists every sentence the sources do not support, and those
   sentences are cut. Numbers that appear in no source are cut without asking.
2. Lint: the repo's own `tools/lint_email.py` rules. If a draft fails, the model gets one repair
   attempt with the exact errors; if it fails again, the draft is rejected and nothing is sent.

There is no silent fallback to the campaign template. A template email to a hand-picked person is
worse than an error you can see.
"""
from __future__ import annotations

import json
import re

from . import config, linting

RULES = """How it must read:
- 50 to 120 words of body. Shorter is better.
- Subject: 2 to 6 words, sentence case, specific to them. No "Re:", no exclamation mark.
- Plain prose only. No bullets, no bold, no markdown, no emoji, no em or en dashes. One link at most.
- Start with them, not with you. No "I hope this finds you well", no "I came across your profile",
  no "my name is", no "I wanted to reach out", no "quick question", no "pick your brain".
- One idea and one ask. The ask is one question they can answer in a line.
- Use contractions. Vary sentence length. Write the way the sender would say it aloud.
- No flattery. State what you noticed and move on.
- Sign with the sender's first name only."""

FIRST = """Write one cold email from the sender to this person. It must open with exactly one of the facts
below, named by its label, and connect that fact to the ask in one sentence. Do not use any fact about
them other than the one you name."""

FOLLOWUP = """Write the single follow-up to the email below. 40 to 80 words. Do not repeat the first email or
introduce a new fact about them. Add one thing worth knowing, then ask the same thing once, more simply.
It replies in the same thread, so do not greet again or re-introduce yourself."""

PROMPT = """You are writing a cold email for a real person to send from their own Gmail.

{job}

WHO IS WRITING (the only sender facts you may use):
{profile}

WHY THEY ARE WRITING (the brief):
{brief}

WHO THEY ARE WRITING TO:
name: {name}
title: {title}
company: {company}

FACTS ABOUT THIS PERSON, each with its source:
{facts}

{rules}

Return only JSON: {{"subject": "...", "body": "...", "evidence": "E1" or null, "why": "one line on why this angle fits them"}}"""

CHECK = """You check a cold email before it is sent. Below are the only sources the writer had, then the email.
List every sentence of the email that states a fact about the recipient, their company, the sender or the
sender's company that the sources do not support. Greetings, questions, offers, requests and opinions are
not facts; do not list them. Copy each sentence exactly as written.
Return only JSON: {{"unsupported": ["..."]}}

SOURCES:
{sources}

EMAIL:
Subject: {subject}

{body}"""


class WriteError(RuntimeError):
    """The email could not be written to the standard. The message says why."""


def sentences(text: str) -> list[str]:
    return [s.strip() for para in (text or "").split("\n") for s in re.split(r"(?<=[.!?])\s+", para) if s.strip()]


def numbers(text: str) -> set[str]:
    return {m.group(0).replace(",", "") for m in re.finditer(r"[$£€]?\d+(?:[.,]\d+)*%?", text or "")}


def unsourced_numbers(text: str, sources: str) -> list[str]:
    known = numbers(sources)
    return [s for s in sentences(text) if numbers(s) - known]


def remove(text: str, lines: list[str]) -> str:
    for line in lines:
        text = text.replace(line, "")
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def parse(reply: str) -> dict:
    match = re.search(r"\{.*\}", reply or "", re.S)
    if not match:
        raise WriteError("The writer gave no JSON")
    try:
        data = json.loads(match.group(0))
    except ValueError as error:
        raise WriteError(f"The writer gave invalid JSON: {error}") from error
    if not isinstance(data, dict) or not (data.get("subject") or "").strip() or not (data.get("body") or "").strip():
        raise WriteError("The writer gave no subject or no body")
    return {"subject": data["subject"].strip(), "body": data["body"].strip(),
            "evidence": data.get("evidence"), "why": str(data.get("why") or "").strip()[:300]}


def _client():
    import anthropic

    return anthropic.Anthropic(api_key=config.anthropic_key())


def ask(prompt: str, model: str | None = None, max_tokens: int = 2000, client=None) -> str:
    client = client or _client()
    response = client.messages.create(model=model or config.model(), max_tokens=max_tokens,
                                      messages=[{"role": "user", "content": prompt}])
    return "".join(block.text for block in response.content if getattr(block, "type", "text") == "text")


def check_claims(subject: str, body: str, sources: str, client=None) -> tuple[str, str, list[str]]:
    """Cut every sentence the sources do not back. Raises when the check itself cannot run."""
    removed = unsourced_numbers(f"{subject}\n{body}", sources)
    reply = ask(CHECK.format(sources=sources[:6000], subject=subject, body=body), config.check_model(), 1024, client)
    match = re.search(r"\{.*\}", reply or "", re.S)
    try:
        data = json.loads(match.group(0)) if match else None
    except ValueError:
        data = None
    if not isinstance(data, dict) or not isinstance(data.get("unsupported"), list):
        raise WriteError("The claim check gave no usable answer")
    present = sentences(f"{subject}\n{body}")
    for line in data["unsupported"]:
        line = str(line).strip().removeprefix("Subject:").strip()
        if line in present and line not in removed:
            removed.append(line)
    if subject in removed or any(line in subject for line in removed):
        subject = ""
    return subject, remove(body, removed), removed


def fact_label(facts: list[dict], label) -> dict | None:
    if not facts:
        return None
    text = str(label or "").strip().upper()
    if not re.fullmatch(r"E?\d+", text):
        raise WriteError("The writer did not name which fact it used")
    index = int(text.lstrip("E")) - 1
    if not 0 <= index < len(facts):
        raise WriteError(f"The writer cited {text}, which is not one of the {len(facts)} facts")
    return facts[index]


def draft(person: dict, facts: list[dict], profile: str, brief: str, kind: str = "first",
          prior: str = "", client=None) -> dict:
    """Write, check, lint, and return the email. Raises WriteError rather than degrade silently."""
    labelled = "\n".join(f"E{i + 1}: {fact['text']} (source: {fact['url']})" for i, fact in enumerate(facts)) or "None."
    job = FIRST if kind == "first" else FOLLOWUP
    if kind == "followup" and prior:
        job += f"\n\nTHE FIRST EMAIL (for context only):\nSubject: {person.get('first_subject', '')}\n{prior}"
    prompt = PROMPT.format(job=job, profile=profile.strip()[:4000], brief=brief.strip()[:4000],
                           name=person.get("name") or "unknown", title=person.get("title") or "unknown",
                           company=person.get("company") or "unknown", facts=labelled, rules=RULES)
    email = parse(ask(prompt, client=client))
    fallback_subject = email["subject"]
    fact = fact_label(facts, email["evidence"]) if kind == "first" else None
    sources = "\n".join([f"Recipient: {person.get('name')}, {person.get('title')} at {person.get('company')}",
                         *(f["text"] for f in facts), profile, brief])
    subject, body, removed = check_claims(email["subject"], email["body"], sources, client)
    if len(sentences(body)) < 2:
        raise WriteError("Too little was left after the claim check")
    if fact:
        words = [w for w in re.findall(r"\w{5,}", fact["text"]) if w.lower() not in ("published", "describes", "itself", "homepage", "headline", "loads", "their")]
        if words and not any(w.lower() in body.lower() for w in words):
            raise WriteError("The claim check removed the very fact the email was built on")
    text = linting.as_text(subject or email["subject"], body)
    verdict = linting.lint(text)
    if not verdict["ok"]:
        repaired = parse(ask(f"{prompt}\n\nYOUR PREVIOUS DRAFT WAS REJECTED. Fix exactly these problems, change nothing else:\n"
                             + "\n".join(f"- {e}" for e in verdict["errors"])
                             + f"\n\nPREVIOUS DRAFT:\nSubject: {subject or email['subject']}\n\n{body}", client=client))
        # A rewrite can invent a new claim, so the repaired draft goes through the claim check too.
        subject, body, again = check_claims(repaired["subject"], repaired["body"], sources, client)
        removed += [line for line in again if line not in removed]
        fallback_subject = repaired["subject"]
        fact = fact_label(facts, repaired["evidence"]) if kind == "first" and facts else fact
        text = linting.as_text(subject or repaired["subject"], body)
        verdict = linting.lint(text)
        if not verdict["ok"]:
            raise WriteError("Rejected by the linter after one repair: " + "; ".join(verdict["errors"]))
    return {"subject": subject or fallback_subject, "body": body, "text": text, "why": email["why"],
            "evidence": fact["text"] if fact else "", "evidence_url": fact["url"] if fact else "",
            "removed": removed, "lint": verdict}
