"""Pick the ten people who actually fit the ask.

One model call for the whole shortlist. It is judgement, not a scraper: the model sees the cause, and
for each candidate the name, title, company and the text their page put around their address. It scores
fit 0-10 and says why. Anything it cannot read stays unsent rather than being guessed at.
"""
from __future__ import annotations

import json
import re

from . import config

PROMPT = """You are choosing who to email for one specific ask. Below is the ask, then the candidates.
Score each candidate 0-10 for how likely they are to be the right person for this exact ask, and say why in
one short sentence.

How to score:
- 8-10: the person who owns the thing being asked about, with a title that proves it.
- 5-7: plausibly right but a level up, down, or sideways.
- 2-4: unlikely; wrong function, or an address that cannot be a person.
- 0-1: a generic inbox (info@, sales@, support@) unless no person is available.

Never invent a fact about a candidate. Use only what is written.

ASK:
{brief}

CANDIDATES:
{candidates}

Return only JSON: {{"ranked": [{{"email": "...", "score": 7, "why": "..."}}]}}
Every candidate must appear once, with its email copied exactly."""


class RankError(RuntimeError):
    pass


def _ask(prompt: str) -> str:
    import anthropic

    client = anthropic.Anthropic(api_key=config.anthropic_key())
    response = client.messages.create(model=config.model(), max_tokens=2000,
                                      messages=[{"role": "user", "content": prompt}])
    return "".join(block.text for block in response.content if getattr(block, "type", "text") == "text")


def parse(reply: str) -> list[dict]:
    match = re.search(r"\{.*\}", reply or "", re.S)
    if not match:
        raise RankError("The ranking gave no JSON")
    try:
        data = json.loads(match.group(0))
    except ValueError as error:
        raise RankError(f"The ranking was not valid JSON: {error}") from error
    ranked = data.get("ranked") if isinstance(data, dict) else None
    if not isinstance(ranked, list) or not ranked:
        raise RankError("The ranking had no 'ranked' list")
    out = []
    for row in ranked:
        if not isinstance(row, dict):
            continue
        raw = row.get("score")
        try:
            score = float(raw) if isinstance(raw, (int, float, str)) else 0.0
        except ValueError:
            continue
        out.append({"email": str(row.get("email", "")).strip().lower(), "score": score,
                    "why": str(row.get("why", "")).strip()[:300]})
    if not out:
        raise RankError("The ranking had no usable rows")
    return out


def rank(brief: str, candidates: list[dict], top: int = 10, ask=None) -> list[dict]:
    """Candidates sorted best first, cut to `top`. Ties keep their incoming order."""
    if not candidates:
        return []
    lines = []
    for index, person in enumerate(candidates[:60], 1):
        lines.append(f"{index}. email: {person['email']}\n   name: {person.get('name') or 'unknown'}\n"
                     f"   title: {person.get('title') or 'unknown'}\n   company: {person.get('company') or person.get('domain') or 'unknown'}\n"
                     f"   page says: {(person.get('context') or '')[:300]}")
    reply = (ask or _ask)(PROMPT.format(brief=brief[:4000], candidates="\n".join(lines)))
    scores = {row["email"]: row for row in parse(reply)}
    merged = []
    for person in candidates:
        row = scores.get(person["email"].lower())
        merged.append({**person, "score": row["score"] if row else 0.0, "why": row["why"] if row else "not scored"})
    merged.sort(key=lambda p: p["score"], reverse=True)
    return merged[:top]
