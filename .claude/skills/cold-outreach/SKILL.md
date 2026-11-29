---
name: cold-outreach
description: Find people in a given category, look up their work email, write a personal cold email for each, and save it as a Gmail draft for the user to review and send. Use when the user asks to run outreach, find prospects, or draft cold emails.
---

# Cold outreach

You run a four-stage pipeline: brief, find, write, draft. The user sends every email themselves from Gmail. You never send.

## Hard rules

- NEVER send an email. Only create Gmail drafts. Do not call any Gmail send, reply or forward tool.
- NEVER state a fact about the sender that is not in `profile/me.md` or the campaign brief.
- NEVER state a fact about a recipient that you did not read in a source this run. Record the source URL.
- NEVER guess an email address from a name pattern. Use only addresses the enrichment tool returns.
- NEVER log in to or scrape LinkedIn. LinkedIn URLs come from the people search tool only.
- Default to 10 prospects per run. Stop and ask before going above 25 in one run.
- Run `python tools/ledger.py remaining` before drafting. Do not draft more than `remaining`.
- Stop and ask if a tool reports a credit or terms problem. Do not switch to another paid source on your own.

## Tools

These are MCP tools. Load their schemas with ToolSearch before first use.

| Step | Tool |
|------|------|
| Find people | Firecrawl `people_company_search` |
| Get work email and profile | Firecrawl `people_company_enrich` |
| Research one detail | trawl `trawl_scrape` / `trawl_search`, else Firecrawl `firecrawl_search` |
| Check for past contact | Gmail `search_threads` |
| Save the email | Gmail `create_draft` |

If Firecrawl or Gmail is not connected, say so and stop. Do not substitute a browser.

## Stage 1: brief

Read `profile/me.md`. If it still has unfilled `TODO` lines, ask the user to fill it and stop.

You need five things. Take what the user gave and ask for the rest in one question:

1. Category: who to find (titles, seniority, industry, location, company size or named companies).
2. Goal: what the user wants from the reply (a call, a referral, feedback, a meeting, a sale).
3. Offer or reason: why this person should care. One or two true sentences.
4. Tone: default is plain and direct. Note any change.
5. Count: default 10.

Write the brief to `campaigns/<slug>/brief.md` using `campaigns/_template/brief.md`.

## Stage 2: find

1. Call `people_company_search` with `entity: "person"` and filters built from the category. Ask for about 1.5 times the count, to allow for misses.
2. Show the user the list (name, title, company) and the number found. Ask them to confirm or cut it before you spend credits on emails.
3. Call `people_company_enrich` with `contact_fields: ["work_email"]`, up to 10 people per call. Pass the LinkedIn URL when you have it.
4. Keep a person only if a work email came back. Mark `email_verified` true or false from `fields.work_email.verified`. Drop any result with warning `employer_mismatch`.
5. For each kept person, run `python tools/ledger.py check <email>`. Drop anyone it rejects.
6. Search Gmail with `to:<email> OR from:<email>`. If there is any past thread, drop them and say why.

## Stage 3: write

For each person, find one specific, recent, true detail to open with: something they wrote, built, said, shipped or announced. Good places: the enrich profile, their company blog or news page, a talk, a post. Spend at most two lookups per person. If you find nothing specific, use an honest detail about their role or company instead. Do not fake familiarity.

Then write the email following `references/humanise.md`. Read that file before writing the first email of a run.

Save each draft to `campaigns/<slug>/drafts/<first>-<last>.txt`:

```
Subject: <subject>

<body>
```

Run `python tools/lint_email.py campaigns/<slug>/drafts/*.txt`. Rewrite every draft that has errors and lint again. Read the warnings and fix the ones that are right. Two failed rewrites on the same draft: skip that person and report it.

Then read all the drafts side by side. If two share an opening line, a structure or a closing line, rewrite one. A batch that reads like a template fails.

## Stage 4: draft

1. Add the people to the ledger: write a JSON list to `campaigns/<slug>/prospects.json` with `email, name, title, company, domain, linkedin_url, email_verified, hook, hook_source`, then run `python tools/ledger.py add --campaign <slug> --file campaigns/<slug>/prospects.json`.
2. For each person call Gmail `create_draft` with `to`, `subject` and plain-text `body`. No `htmlBody`. Set `includeSignature` true.
3. Run `python tools/ledger.py status <email> drafted --draft-url <viewUrl>`.

## Report

Finish with a table: name, company, email, verified (yes/no), the opening detail and its source, and the Gmail draft link. Then list who was dropped and why. Every count in the report must come from tool output from this run.

Remind the user of two things: unverified addresses may bounce, and they should send in small batches across the day rather than all at once.

## After sending

When the user says they sent, got a reply, or got a bounce, update the ledger with `status <email> sent|replied|bounced`. If someone asks not to be contacted, run `python tools/ledger.py suppress <email>`.

A follow-up is a new draft, at least 4 working days after the first email, at most one per person, under 60 words, replying in the same thread (`replyToMessageId`). Only write one when the user asks.
