# Cold email agent

A Claude Code agent that finds people in a category you name, looks up their work email, writes one personal email per person, and saves each as a draft in your Gmail. You read the drafts and send them yourself.

## What it needs

- Claude Code, opened in this folder.
- The Firecrawl connector (people search and work email lookup). Lookups use Firecrawl credits.
- The Gmail connector (creates drafts, checks for past threads).
- Python 3.10 or newer for the two helper scripts. No packages to install.

## First run

1. Fill in `profile/me.md`. The agent only states facts about you that are written there.
2. In Claude Code, run:

   ```
   /outreach heads of product at fintech startups in Bengaluru | a 15 minute call about breaking into product
   ```

3. The agent shows you the people it found and waits for you to confirm before it looks up emails.
4. It writes the emails, checks them, and saves them as Gmail drafts. It ends with a table of who, why, and the draft links.
5. Open Gmail, edit anything you like, and send.

## What it will not do

- Send email. It only creates drafts.
- Guess an email address from a name.
- Log in to or scrape LinkedIn. Profile URLs come from the people search data source.
- Email the same person twice, or anyone on the suppression list.
- Draft more than 20 emails a day (set `COLD_EMAIL_DAILY_CAP` to change this).

## Keeping track

```
python tools/ledger.py stats
python tools/ledger.py list --status drafted
python tools/ledger.py status someone@example.com sent
python tools/ledger.py suppress someone@example.com
```

Or tell the agent in plain words ("Meera replied", "the one to Daniel bounced") and it updates the ledger.

## Before you send

Cold email is regulated. Rules differ by country (for example CAN-SPAM in the US, GDPR and PECR in the UK and EU). Keep volumes low, write to people for whom the email is relevant to their job, say who you are, and stop when someone asks you to. Prospect data in `data/` and `campaigns/` is git-ignored and should stay on your machine.

## Tests

```
python -m unittest discover -s tests -v
```
