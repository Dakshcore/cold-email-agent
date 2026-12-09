# The sending platform

This is the self-hosted sending platform: FastAPI, Celery, Postgres, Redis, Next.js, in Docker
Compose. It is **not** needed for the ten-a-day workflow; the tool for that is in the parent
directory (`outreach/`, see `../README.md`).

Every path in this file is relative to **this** directory. Run `docker compose` from here.

---

This repo holds two things:

1. **A draft-only outreach agent for Claude Code** (`.claude/`, `tools/`, `profile/`, `campaigns/`). It finds people, writes one email per person and saves each as a Gmail draft. You send the drafts. Start it with `/outreach`.
2. **A self-hosted sending platform** (`backend/`, `frontend/`). It imports leads, writes emails, sends them over your own SMTP mailbox, follows up, reads replies and shows the numbers. The rest of this file is about the platform.

## What the platform does

- **Leads**: CSV import with duplicate removal, address checks (syntax, and mail servers when `VERIFY_MX=true`), scoring. Addresses on the suppression list are not imported. Optional columns record the facts the country rules need: `country` (two letters; `UK` is read as `GB`), `subscriber_type` (`corporate` or `individual`), `address_source` (where the address is published), and `consent_at` with `consent_source` (consent counts only when both are given).
- **Email writing**: Claude writes each email from the campaign template and the lead's details. Without `ANTHROPIC_API_KEY` it sends the template with names filled in.
- **Research**: each lead gets a list of facts with a source URL: what the company website says it does and which well-known tools it loads, recent posts from its RSS or Atom feed (older than `RESEARCH_MAX_AGE_DAYS` are dropped), and facts you add by hand or in the CSV `evidence` and `evidence_url` columns. Research fetches only the lead's own website and refuses private network addresses.
- **Email writing with one cited fact**: the model must open with exactly one of the lead's facts and name it. The send log records which fact and its source URL. A second, smaller model (`ANTHROPIC_CHECK_MODEL`) then checks every sentence against the sources the writer had and removes those no source backs; numbers that appear in no source are removed without asking it. If the check cannot run, too little is left, or the cited fact was removed, the campaign's own template is sent instead. What was removed is saved with the email. A template can print the best fact with `{{ evidence.text }}`.
- **Campaigns**: the first email and typed follow-ups. Each follow-up has one job, `value`, `proof`, `question` or `breakup`, and a delay in days. Follow-ups reply in the same thread.
- **Reply-aware branching**: a reply is sorted into positive, negative, out of office, wrong person or neutral; one asking to stop is an opt-out whatever its class. Positive: the sequence stops and a reply with your `CALENDLY_URL` booking link is drafted into the review queue. Out of office: the next step moves to the day after the return date in the message, or a week later if none is given. Wrong person: a short reply asking who handles it is drafted into the review queue. Drafts are never sent until you approve them.
- **Send windows**: each campaign has sending hours (default 9-17, Monday to Friday) and a timezone. A lead's own timezone from the CSV wins. Emails outside the window wait for it to open. No more than `MAX_TOUCHES_PER_COMPANY_PER_WEEK` emails go to people at one company in any 7 days; the rest wait.
- **A/B tests**: two variants, assigned at random to new leads. A winner on reply rate is named only after `AB_MIN_SAMPLE` sends per side and when a sequential test (mSPRT) says the difference is beyond chance at `AB_ALPHA`. Because the test is sequential, you can look at results as often as you like. In a simulation run here, 300 A/A tests checked after every send named a false winner 5 times with this test and 96 times with a plain repeated z-test. With a true 3% vs 10% reply rate it found the right winner in 50 of 50 runs.
- **Sending**: SMTP with a pause between emails, retries on connection errors, a circuit breaker, a daily cap per sending address (UTC day), including the default `SMTP_USER` account. Mailboxes connected on the Deliverability page are used instead of the default account once a workspace has any. A lead gets a campaign's first email once: the lead is claimed in the database before the email goes out, and one run per campaign holds a lock.
- **Opt-out**: every email has the sender's name and postal address, an unsubscribe link and one-click `List-Unsubscribe` headers. Leads who unsubscribe, bounce, or reply asking to stop are never emailed again, by any route. Opt-outs take effect at once, whatever delay the law allows.
- **Country rules**: each lead gets a country from the import file, else its email domain (`.de`, `.co.uk`; generic ones such as `.io` are ignored), else its timezone, else `DEFAULT_COUNTRY`. That country's rule decides whether a first email may go out, and the verdict is saved on the lead. Refused leads are not picked by campaigns, and the send path decides again just before SMTP, so a stale verdict cannot slip through; a refused send is logged and its claim released. The footer says why the person got the email in the wording the rule needs. A country with no rule set is refused unless `UNLISTED_COUNTRY_RULE` says otherwise. The Compliance page lists the rules, and `POST /api/leads/recheck-compliance` decides again for every lead after you change a setting. `PATCH /api/leads/{id}/compliance` records a missing fact.

  | Country | Law | First email allowed when | Opt-out deadline in the law | Checked against |
  |---|---|---|---|---|
  | US | CAN-SPAM, 15 U.S.C. 7704 | always, with a working opt-out; says it is a solicitation | 10 business days | [statute](https://www.law.cornell.edu/uscode/text/15/7704) |
  | GB | PECR regulation 22 | the recipient is a corporate subscriber | none named | [ICO](https://ico.org.uk/for-organisations/direct-marketing-and-privacy-and-electronic-communications/business-to-business-marketing/) |
  | DE | UWG section 7(2) no. 2 | consent is recorded | none named | [statute](https://www.gesetze-im-internet.de/uwg_2004/__7.html) |
  | CA | CASL sections 10(9)(b), 11(3) | the address is published and the email concerns the person's role | 10 business days | [statute](https://laws-lois.justice.gc.ca/eng/acts/E-1.6/page-2.html) |
  | AU | Spam Act 2003, Schedule 2 clause 4 | the address is published and the email concerns the person's role | 5 working days | [ACMA](https://www.acma.gov.au/avoid-sending-spam) |
  | FR | CNIL guidance on B2B prospecting | the email concerns the person's job | none named | [CNIL](https://www.cnil.fr/fr/la-prospection-commerciale-par-courrier-electronique-sms-mms-et-automate-dappel) |
  | AT | TKG 2021 section 174(3) | consent is recorded | none named | secondary source only |
  | NL | Telecommunicatiewet article 11.7 | consent is recorded | none named | secondary source only |

- **Suppression list**: one list of addresses and domains (`acme.io`, `@acme.io` or `*.acme.io`; a domain covers its subdomains). It is checked when a campaign picks leads, when a follow-up is due, and again just before each email goes out. Unsubscribes, stop replies and hard bounces are added on their own, apply to every workspace and cannot be removed. Entries you add apply to your workspace only. Manage it on the Compliance page or at `/api/suppressions`.
- **Consent and contact record**: an append-only log of each lead's import and source, the facts it was imported with, consent and compliance changes, every email sent, every refused send, every suppression, opt-out and bounce, with times. The database refuses UPDATE, DELETE and TRUNCATE on it. Each row's SHA-256 hash covers the row and the hash before it, so a row changed by someone who switches the guard off is found by `GET /api/audit/verify`, which also reports any email sent after an opt-out. `GET /api/audit/export?format=csv|pdf&email=` downloads the whole record or one person's; the `X-Chain-Ok` header says whether the chain is intact.
- **Replies**: reads the inbox over IMAP, matches replies to sent emails, stops the sequence for anyone who answers. It reads the default inbox and the inbox of every connected mailbox.
- **Bounces**: a bounce is hard (the address is dead: the lead is suppressed at once) or soft (mailbox full, temporary or policy refusal: counted, and the third one suppresses the lead). Delay notices are ignored.
- **Review before sending**: every campaign email, first email and follow-up, is written and then held in the review queue. A person approves it, edits it (the edited text is what goes out) or rejects it (that lead gets nothing more from that campaign). An approved email goes out at the next sequence run, which approval starts at once, with the same pacing, daily cap and threading as any other send. A campaign can be switched to auto-send, but even then an email skips review only when the mailbox it would go out from has proven itself: at least `AUTO_SEND_MIN_SENDS` (100) campaign emails sent, and a bounce rate below `AUTO_SEND_MAX_BOUNCE_RATE` (2%) over the most recent of them. Until then it is queued with the reason. The Deliverability page shows each mailbox's record. Queued, approved and rejected emails are written to the record.
- **Tracking**: opens and clicks. A click link only redirects to a URL that was in the email that was sent. Each open and click is logged with its time and user agent (no IP address), and marked as a person or a machine:
  - **Opens**: Apple Mail fetches images itself through a proxy when Mail Privacy Protection is on, and it uses the bare user agent `Mozilla/5.0` on iOS 15, iPadOS 15 and macOS 12 whether that protection is on or not ([SocketLabs](https://help.socketlabs.com/docs/identifying-apple-mpp-opens-in-notification-api-events), which points to the [M3AAWG](https://www.m3aawg.org/) paper on non-human interactions). So every open with that user agent is set apart, and so is any open from a script (`curl`, `python-requests` and the like). This undercounts: a real Apple Mail user who opens the email is counted as a machine. Gmail's image proxy is counted as a person, because Gmail fetches images when the email is opened. Open rate is shown as an estimate only.
  - **Clicks**: a click by a script, a click within `BOT_CLICK_SECONDS` (60) of the send, and two different links clicked within `BOT_CLICK_BURST_SECONDS` (2) of each other are taken to be a mail security scanner. These two thresholds are my own guess, not a measured or published figure. Tune them to your own data.
- **Analytics**: click rate (clicks by a person, over delivered emails) is the main figure. Reply rate is per lead delivered and leaves out leads whose only answer was an out-of-office reply; those are counted separately. Opens are shown as an estimate, with Apple proxy and script opens set apart. Bounce rate is over all send attempts. The raw open and click counts stay visible next to the filtered ones. Mailbox health (below) still uses raw opens, because there an open is a sign the email reached the inbox, and dropping Apple opens would wrongly slow down a mailbox whose list is mostly Apple users.
- **Sending domain setup**: you name a separate domain for outreach (the main business domain and free-mail domains are refused). The page lists the SPF, DKIM, DMARC and MX records to publish, checks them with live DNS lookups and shows each as ok, warning or failed. The DKIM value comes from your mail provider; you paste it in. With `CLOUDFLARE_API_TOKEN` set it can create the missing records in Cloudflare and never overwrites an existing one.
- **Warmup**: a connected mailbox starts at `WARMUP_START_PER_DAY` (5) emails a day and grows by `WARMUP_GROWTH` (20%) a day up to its own limit. Campaign mail and warmup mail share that allowance. Every 10 minutes, inside `WARMUP_HOURS` on weekdays, each warming mailbox may send one plain email to another inbox you own, at random times. The receiving mailbox marks it read, moves it out of the spam folder if it landed there, and answers some of them.
- **Mailbox health**: per mailbox, over the last 7 days: bounce rate, open rate, reply rate and the share of warmup mail that landed in spam. Once a day this sets a throttle. A bounce rate over `MAX_BOUNCE_RATE` (3%) cuts the mailbox to a quarter of its volume and pauses its warmup until you press Resume. An open rate under `MIN_OPEN_RATE` (15%) or a high spam-folder rate halves it each day, down to a quarter. A healthy mailbox climbs back by a quarter a day. The score is also the `coldemail_mailbox_reputation` metric.
- **DMARC reports**: aggregate reports are read from the inboxes or uploaded as `.xml`, `.gz` or `.zip`, and summed per domain: messages seen, passed and failed.
- **Dashboard**: login, leads (with the leads that cannot be emailed yet and why), campaigns, review queue, analytics, a Deliverability page (sending domain, mailboxes, DMARC reports) and a Compliance page (suppression list, country rules, the record with verify and export).
- **Access**: every data route needs a login token or an API key. Metrics too.
- **Workspaces**: each account has its own workspace. Leads, campaigns, mailboxes, send logs, the review queue and analytics are filtered by it, and another workspace's IDs return 404. The first account can always sign up; after that sign-up is closed unless `ALLOW_REGISTRATION=true`.

## What is not finished

Say these out loud before relying on them:

- **Lead targeting**: a campaign send goes to every lead that is verified or enriched and has not had that campaign yet, 50 per run. There is no way yet to pick which leads belong to which campaign.
- **Warmup limits**: warmup runs between mailboxes you connect yourself, so you need at least two. An address in `WARMUP_SEED_ADDRESSES` receives warmup mail but has no login here, so nothing opens or answers it and its spam folder is not checked. There is no shared warmup network. The spam-folder rate is measured on warmup mail only, not on campaign mail.
- **Mailbox passwords** are stored in the database as plain text. Use app passwords, and keep the database private.
- **No domain gate**: sending is not blocked when a domain's DNS check is red. The checklist is advice.
- **Domain reputation** is the Spamhaus domain blocklist lookup and your DMARC reports. Google Postmaster Tools and Microsoft SNDS are not connected.
- **Mail server certificates** are not verified on SMTP and IMAP connections.
- **No LinkedIn data**: the platform does not read LinkedIn. The old Playwright scraper broke LinkedIn's terms, and Proxycurl, the API it fell back to, shut down on 4 July 2025 after LinkedIn sued its maker, Nubela. Both are gone, and so is the Firecrawl step that guessed a company's domain from its name. Enrichment is now the research step only. A `linkedin_url` column is still stored if you import one, but nothing fetches it.
- **Country rules are not legal advice**: they are a summary of each law, checked against the sources in the table. The AT and NL rules come from a secondary source only. The rules see only the facts you give them: whether an address is published, whether someone is a corporate subscriber and whether consent was given are your claims, not checked here. Countries without a rule set are refused by default.
- **The record and erasure**: the record cannot be edited, so a GDPR erasure request cannot remove a person's rows from it. Keeping proof of an opt-out is usually a lawful reason to keep the address, but decide this with your own adviser. The record starts when migration 0004 runs; emails sent before that are not in it. The PDF export prints Latin-1 only (other characters show as `?`); the CSV keeps them exactly.
- **Research limits**: no funding, hiring or news-site data; only the lead's own website and what you enter. The address check before a fetch and the connection itself are separate lookups, so a domain whose DNS changes between them (DNS rebinding) could reach a private address.
- **Model claim check**: covered by unit tests with a fake model only. No real API call has been made, so how well the small model catches unsupported claims is not measured.
- **A/B tests**: two variants only, reply rate only.
- **Analytics limits**: opens and clicks recorded before migration 0005 have no event log, so they are shown as "unclassified", not as a person or a machine. The Apple rule cannot tell a real Apple Mail open from a proxy fetch. The scanner rules for clicks are heuristics, so some scanner clicks will count as a person and some real clicks as a scanner.
- **Review queue**: emails are reviewed one at a time; there is no bulk approve.
- **Send windows**: weekdays only; no holiday calendar.
- **Stubs**: The LinkedIn step of multi-channel sequences does nothing. CRM sync, DeepL translation and the Hunter email finder are thin wrappers that have not been run against the real services.
- **Not tested here**: a real call to the Claude API, an outside mail provider such as Gmail or Outlook, and the dashboard pages beyond the login page loading. The stack has been run in Docker Compose against a local Postfix and Dovecot server: send, follow-up, tracking, replies, bounce reports and unsubscribe, plus two workspaces kept apart, a double Send, the daily cap on the default SMTP account and closed sign-up. A second part of that run covers connected mailboxes: warmup between two mailboxes (including one email moved to the spam folder and rescued), campaign mail through a mailbox, a hard bounce, three soft bounces from a full mailbox, the health check pausing a bouncing mailbox, a DMARC report by upload and by email, and the domain check doing live lookups for `example.org`. The Cloudflare calls were tested against a fake HTTP transport only, never the real API. No domain has been taken through the wizard to an all-green result with real DNS. The Deliverability page was only checked to load. A third part covers research and reply rate: research from a local test website and feed, the cited fact and its URL in the send log, typed follow-ups in one thread, the company touch cap, a lead held until 9:00 in Asia/Tokyo, an A/B test with subjects per variant, positive, out-of-office and wrong-person replies with their drafts, approving a draft in the review queue (sent as a threaded reply with the booking link), and migrating down and up again. A fourth part covers compliance: an import with country and consent columns, an opted-out address skipped at import, a domain suppression that stops a campaign before any lead is picked, a German lead refused at send time after its saved verdict was made stale, the US and German footers in delivered mail, an unsubscribe that lands on the shared suppression list, the record's chain check, CSV and PDF export, the database refusing UPDATE, DELETE and TRUNCATE, an edit made with the guard switched off being caught, and migration 0004 down and up with the list rebuilt from the leads. The Compliance page was only checked to load. A fifth part covers review and analytics: first emails and a follow-up held in the review queue with nothing delivered, approve, edit and reject, a second approval refused, the approved follow-up sent in the same thread, auto-send held for an unproven mailbox and allowed once the rule is met, a strict bounce rule making a mailbox untrusted, Apple-proxy, script and browser opens, a too-early click, a script click, a two-link burst, an out-of-office answer left out of reply rate, and migration 0005 down and up. In that run the auto-send rule was relaxed (`AUTO_SEND_MIN_SENDS=0`) so earlier parts could send, and the real thresholds were applied per task; the defaults themselves are covered by unit tests. The Review, Analytics and Deliverability pages were only checked to load. That run had no Claude API key, so emails came from templates.
- **One install, one sender**: `COMPANY_NAME`, `COMPANY_ADDRESS`, the default SMTP account and its daily cap are set once in `.env` and shared by every workspace. Workspaces keep data apart; they do not give each tenant its own sender identity yet. For the same reason an opt-out or bounce recorded in one workspace blocks that address in every workspace.
- **Upgrading an old database**: migrations start from an empty database. A database made before migrations existed (tables created at start-up) has no `workspace_id` columns and must be recreated: `docker compose down -v`, then start again.

## Before you send anything

Cold email is regulated. In `.env`, set `COMPANY_NAME` and `COMPANY_ADDRESS` to your real details; sending is refused until both are set. Set `TRACKING_DOMAIN` to the public `https://` address of the API; sending is also refused while it is empty, plain http, or points at localhost or a private network, because recipients could not open the unsubscribe link. `ALLOW_INSECURE_TRACKING_DOMAIN=true` lifts that for local testing only. You are responsible for following the rules where your recipients live (CAN-SPAM, GDPR/PECR, CASL and others). Leads whose country cannot be worked out are refused until you give a `country` column or set `DEFAULT_COUNTRY`; set it only if most of your leads really are in that country.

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
cd .. && python -m unittest discover -s tests -v     # the tool in the parent directory
```

## Layout

- `backend/app/api`: HTTP routes. `services`: the logic. `tasks`: Celery jobs. `models`: tables.
- `frontend/app`: Next.js pages. `frontend/lib/api.ts`: API client.
- `backend/alembic`: database migrations.

## Stack

FastAPI, SQLAlchemy, Celery, PostgreSQL, Redis, Next.js, Tailwind, Docker Compose. Licence: MIT (see `LICENSE`). Emails are written by the Claude model named in `ANTHROPIC_MODEL`.
