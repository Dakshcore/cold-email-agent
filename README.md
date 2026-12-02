# Cold Email Agent

This repo holds two things:

1. **A draft-only outreach agent for Claude Code** (`.claude/`, `tools/`, `profile/`, `campaigns/`). It finds people, writes one email per person and saves each as a Gmail draft. You send the drafts. Start it with `/outreach`.
2. **A self-hosted sending platform** (`backend/`, `frontend/`). It imports leads, writes emails, sends them over your own SMTP mailbox, follows up, reads replies and shows the numbers. The rest of this file is about the platform.

## What the platform does

- **Leads**: CSV import with duplicate removal, address checks (syntax, and mail servers when `VERIFY_MX=true`), scoring.
- **Email writing**: Claude writes each email from the campaign template and the lead's details. Without `ANTHROPIC_API_KEY` it sends the template with names filled in.
- **Campaigns**: multi-step sequences with a delay per step, A/B subject tests, a review queue for approving emails before they go out.
- **Sending**: SMTP with a pause between emails, retries on connection errors, a circuit breaker, a daily cap per sending address (UTC day), including the default `SMTP_USER` account. A lead gets a campaign's first email once: the lead is claimed in the database before the email goes out, and one run per campaign holds a lock.
- **Opt-out**: every email has the sender's name and postal address, an unsubscribe link and one-click `List-Unsubscribe` headers. Leads who unsubscribe, bounce, or reply asking to stop are never emailed again, by any route.
- **Replies**: reads the inbox over IMAP, matches replies to sent emails, stops the sequence for anyone who answers. Bounce reports from mail servers mark the lead as bounced.
- **Tracking**: opens and clicks. A click link only redirects to a URL that was in the email that was sent.
- **Dashboard**: login, leads, campaigns, review queue and analytics.
- **Access**: every data route needs a login token or an API key. Metrics too.
- **Workspaces**: each account has its own workspace. Leads, campaigns, mailboxes, send logs, the review queue and analytics are filtered by it, and another workspace's IDs return 404. The first account can always sign up; after that sign-up is closed unless `ALLOW_REGISTRATION=true`.

## What is not finished

Say these out loud before relying on them:

- **Lead targeting**: a campaign send goes to every lead that is verified or enriched and has not had that campaign yet, 50 per run. There is no way yet to pick which leads belong to which campaign.
- **Warmup**: sends only to inboxes you list in `WARMUP_SEED_ADDRESSES`. It is not scheduled and has not been tested.
- **LinkedIn enrichment**: on by default and runs every 6 hours for leads that have a LinkedIn URL. It has not been tested against LinkedIn. Automated profile reading is against LinkedIn's terms; set `ENABLE_LINKEDIN_ENRICHMENT=false` to turn it off.
- **Company website enrichment**: guesses the domain from the company name (`Acme Ltd` becomes `acmeltd.com`), so it is often wrong.
- **Stubs**: OSINT research returns nothing. The LinkedIn step of multi-channel sequences does nothing. CRM sync, DNS setup, DeepL translation and the Hunter email finder are thin wrappers that have not been run against the real services.
- **Not tested here**: a real call to the Claude API, an outside mail provider such as Gmail or Outlook, and the dashboard pages beyond the login page loading. The stack has been run in Docker Compose against a local Postfix and Dovecot server: send, follow-up, tracking, replies, bounce reports and unsubscribe, plus two workspaces kept apart, a double Send, the daily cap on the default SMTP account and closed sign-up. The review queue's approve step and sending through rows of the `Mailbox` table were not part of that run.
- **One install, one sender**: `COMPANY_NAME`, `COMPANY_ADDRESS`, the default SMTP account and its daily cap are set once in `.env` and shared by every workspace. Workspaces keep data apart; they do not give each tenant its own sender identity yet. For the same reason an opt-out or bounce recorded in one workspace blocks that address in every workspace.
- **Upgrading an old database**: migrations start from an empty database. A database made before migrations existed (tables created at start-up) has no `workspace_id` columns and must be recreated: `docker compose down -v`, then start again.

## Before you send anything

Cold email is regulated. In `.env`, set `COMPANY_NAME` and `COMPANY_ADDRESS` to your real details; sending is refused until both are set. Set `TRACKING_DOMAIN` to the public `https://` address of the API; sending is also refused while it is empty, plain http, or points at localhost or a private network, because recipients could not open the unsubscribe link. `ALLOW_INSECURE_TRACKING_DOMAIN=true` lifts that for local testing only. You are responsible for following the rules where your recipients live (CAN-SPAM, GDPR/PECR, CASL and others).

## Run it

```bash
cp .env.example .env   # then fill it in: POSTGRES_PASSWORD and REDIS_PASSWORD are required
docker compose up -d --build
```

The backend container applies database migrations (`alembic upgrade head`) before it starts. Postgres and Redis listen on `127.0.0.1` only. The containers run the code that was built into the image, so rebuild after changing backend code. After changing a model, write a migration: `cd backend && alembic revision --autogenerate -m "what changed"`.

- Dashboard: http://localhost:3000 (create the first account on the login page)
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
- `backend/alembic`: database migrations.

## Stack

FastAPI, SQLAlchemy, Celery, PostgreSQL, Redis, Next.js, Tailwind, Docker Compose. Licence: MIT (see `LICENSE`). Emails are written by the Claude model named in `ANTHROPIC_MODEL`.
