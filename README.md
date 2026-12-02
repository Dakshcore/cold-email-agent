# Cold Email Agent

This repo holds two things:

1. **A draft-only outreach agent for Claude Code** (`.claude/`, `tools/`, `profile/`, `campaigns/`). It finds people, writes one email per person and saves each as a Gmail draft. You send the drafts. Start it with `/outreach`.
2. **A self-hosted sending platform** (`backend/`, `frontend/`). It imports leads, writes emails, sends them over your own SMTP mailbox, follows up, reads replies and shows the numbers. The rest of this file is about the platform.

## What the platform does

- **Leads**: CSV import with duplicate removal, address checks (syntax, and mail servers when `VERIFY_MX=true`), scoring.
- **Email writing**: Claude writes each email from the campaign template and the lead's details. Without `ANTHROPIC_API_KEY` it sends the template with names filled in.
- **Campaigns**: multi-step sequences with a delay per step, A/B subject tests, a review queue for approving emails before they go out.
- **Sending**: SMTP with a pause between emails, retries on connection errors, a circuit breaker, a daily cap per mailbox.
- **Opt-out**: every email has the sender's name and postal address, an unsubscribe link and one-click `List-Unsubscribe` headers. Leads who unsubscribe, bounce, or reply asking to stop are never emailed again, by any route.
- **Replies**: reads the inbox over IMAP, matches replies to sent emails, stops the sequence for anyone who answers. Bounce reports from mail servers mark the lead as bounced.
- **Tracking**: opens and clicks. A click link only redirects to a URL that was in the email that was sent.
- **Dashboard**: login, leads, campaigns, review queue and analytics.
- **Access**: every data route needs a login token or an API key. Metrics too.

## What is not finished

Say these out loud before relying on them:

- **Lead targeting**: a campaign send goes to every lead that is verified or enriched and has not had that campaign yet, 50 per run. There is no way yet to pick which leads belong to which campaign.
- **Warmup**: sends only to inboxes you list in `WARMUP_SEED_ADDRESSES`. It is not scheduled and has not been tested.
- **LinkedIn enrichment**: on by default and runs every 6 hours for leads that have a LinkedIn URL. It has not been tested against LinkedIn. Automated profile reading is against LinkedIn's terms; set `ENABLE_LINKEDIN_ENRICHMENT=false` to turn it off.
- **Company website enrichment**: guesses the domain from the company name (`Acme Ltd` becomes `acmeltd.com`), so it is often wrong.
- **Stubs**: OSINT research returns nothing. The LinkedIn step of multi-channel sequences does nothing. CRM sync, DNS setup, DeepL translation and the Hunter email finder are thin wrappers that have not been run against the real services.
- **Not tested here**: a real call to the Claude API, an outside mail provider such as Gmail or Outlook, and the dashboard pages beyond the login page loading. The stack has been run in Docker Compose against a local Postfix and Dovecot server: send, follow-up, tracking, replies, bounce reports and unsubscribe.
- **No database migrations**: tables are created at start-up. Changing a model on a database that already has data needs a manual change.

## Before you send anything

Cold email is regulated. In `.env`, set `COMPANY_NAME` and `COMPANY_ADDRESS` to your real details; sending is refused until both are set. Set `TRACKING_DOMAIN` to a public address of the API, or unsubscribe links will not work for recipients. You are responsible for following the rules where your recipients live (CAN-SPAM, GDPR/PECR, CASL and others).

## Run it

```bash
cp .env.example .env   # then fill it in
docker-compose up -d
```

- Dashboard: http://localhost:3000 (create an account on the login page)
- API docs: http://localhost:8000/docs
- Metrics: http://localhost:8000/metrics (needs a login)

## Tests

```bash
cd backend && python -m pytest tests -q     # platform, needs no database
python -m unittest discover -s tests -v     # draft-only agent tools, from the repo root
```

## Layout

- `backend/app/api`: HTTP routes. `services`: the logic. `tasks`: Celery jobs. `models`: tables.
- `frontend/app`: Next.js pages. `frontend/lib/api.ts`: API client.
- `scripts/setup.sh`: writes every platform file from scratch. Keep it in step with the code.

## Stack

FastAPI, SQLAlchemy, Celery, PostgreSQL, Redis, Next.js, Tailwind, Docker Compose. Emails are written by the Claude model named in `ANTHROPIC_MODEL`.
