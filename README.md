# Cold email, for one person

Ten emails at a time, to people you chose, written and checked before you send. Runs on your laptop.
No Docker, no database, no queue: a CLI, a CSV ledger, your own Gmail.

```bash
uv run outreach init   --slug q1                            # scaffold the brief
uv run outreach add    --slug q1 --csv people.csv
uv run outreach find   --slug q1 --companies companies.txt --top 10
uv run outreach draft  --slug q1                            # writes, checks, saves Gmail drafts
uv run outreach send   --slug q1 --yes                      # only when you mean it
uv run outreach followup --slug q1 --after 4
uv run outreach sync   --slug q1                            # who replied, who said no
```

## What it does

1. **Finds people.** Reads a company's own homepage, about and team pages and keeps every address
   the page publishes, with the text around it (usually the name and the title). Hunter is used only
   if `HUNTER_API_KEY` is set. No LinkedIn: its scrapers broke its terms and the APIs that replaced
   them are gone.
2. **Ranks them.** One model call scores each candidate 0-10 against your brief and says why. You
   see the ranking before anything is written.
3. **Writes one email per person.** One researched fact from their own site or feed, named with its
   URL, opening the email. The sender may only use facts from `profile/me.md` and the brief.
4. **Checks it twice, and fails closed.** A cheaper model lists every sentence your sources do not
   support and cuts them; the repo's own linter then rejects stock phrases, dashes, markdown, emoji,
   a fake `Re:`, a missing ask, and wrong length. One repair attempt, then the draft is rejected.
   There is no silent fallback to a template.
5. **Drafts, then sends.** Drafts go into Gmail Drafts; you read them and send, or run `send --yes`.
6. **Follows up once, in the same thread.** `followup` writes a 40-80 word reply under the original
   `Message-ID`, four days later, only for people who have not answered.
7. **Remembers.** A CSV ledger stops duplicates across campaigns, keeps a suppression list, and
   records who replied or said no. `sync` reads your inbox and updates it.

## Rules the code enforces

- Nothing is sent without `send --yes`.
- An email that fails the claim check or the linter is never written to disk or to Gmail.
- One fact per first email, and it must survive the claim check.
- A person is claimed once in the ledger, so a second campaign cannot email them again.
- An opt-out, a bounce or a "not interested" reply suppresses the address everywhere.

## What it does not do

- **No open or click tracking.** A tracking pixel is a spam signal and at ten emails a day it buys
  nothing. Replies are the metric that matters, and `sync` counts them.
- **No sending infrastructure.** No warmup, no rotating mailboxes, no domain setup. That is the
  other half of this repo, in `platform/`, and it is over-built for ten a day.
- **No mailbox verification.** Addresses come from a page that publishes them. Role inboxes such as
  `info@` are found and ranked down, not deleted.
- **No HTML emails.** Plain text only, because that is what a person writes.
- **No invented facts.** If a person's site cannot be read, the email says less, or the draft fails.

## Setup

```bash
cp .env.example .env
```

Set `ANTHROPIC_API_KEY`, `SENDER_NAME` and `SENDER_EMAIL`, then pick one mail provider. The provider
is chosen from your address; `MAIL_PROVIDER` overrides it.

**Outlook.com, Hotmail, Live, Microsoft 365.** Outlook stopped accepting a password for SMTP on
16 September 2024 (`5.7.139 basic authentication is disabled`), so an app password cannot work and
none is asked for. The tool uses Microsoft Graph with a device-code sign-in. One step cannot be
automated: the free app registration that issues a client id.

1. portal.azure.com → Microsoft Entra ID → App registrations → New registration.
2. Name it `outreach`; account types "Accounts in any organizational directory and personal Microsoft
   accounts"; leave the redirect URI empty.
3. Authentication → Advanced settings → **Allow public client flows: Yes**. Save.
4. API permissions → Add a permission → Microsoft Graph → Delegated → `Mail.Send` and `Mail.ReadWrite`.
5. Copy the **Application (client) ID** into `MS_CLIENT_ID` in `.env`.

```bash
uv run outreach login     # prints a code, opens microsoft.com/devicelogin
```

The refresh token is cached in `.tokens.json` (git-ignored, mode 600) and renewed on its own.

**Gmail.** Account → Security → 2-Step Verification → App passwords, then set
`GMAIL_APP_PASSWORD`. SMTP and IMAP with that password; no OAuth client needed.

**Anything else.** `MAIL_PROVIDER=smtp` plus `SMTP_HOST`, `SMTP_PORT`, `IMAP_HOST` and
`SMTP_PASSWORD`, for a domain or a relay that still allows password auth.

Then fill in the two files the writer is allowed to use:

- `profile/me.md`: who you are, what you have done, how you write. A `TODO` anywhere in it blocks
  drafting.
- `campaigns/<slug>/brief.md`: the cause, who to write to, the one ask, the offer, the tone.

```bash
uv run outreach doctor     # keys, model ids, mail login, profile filled
```

`doctor` makes one tiny API call and one mail login. If both pass, `draft` will work.

## The brief is the whole product

Every good cold email answers three questions in under 120 words: why **this** person, why **now**,
and what is the smallest thing you can ask for. The brief holds the last two; research holds the
first. If the brief is vague, the emails are vague, and no model fixes that.

## Layout

- `outreach/`: the tool. `people` (find), `research` (facts), `rank`, `write` (the two gates),
  `mail` (provider choice), `microsoft` (Graph), `gmail` (SMTP/IMAP), `cli`. `linting.py` imports
  `tools/lint_email.py`, so this half and the Claude Code half cannot drift apart.
- `tools/`: the shared draft linter and the CSV ledger.
- `profile/me.md`, `campaigns/<slug>/`: your facts and one campaign each. Git-ignored.
- `.claude/skills/cold-outreach/`: the same pipeline as a Claude Code skill, for driving it with MCP
  tools instead of the CLI.
- `platform/`: the self-hosted sending platform (FastAPI, Celery, Postgres, Next.js). Kept for
  reference, with its own README; not needed for the ten-a-day workflow.

## Tests

```bash
python -m unittest discover -s tests -v                 # the tool: no keys, no network
cd platform/backend && python -m pytest tests -q        # the platform: needs no database
```

## Licence

MIT. See `LICENSE`.
