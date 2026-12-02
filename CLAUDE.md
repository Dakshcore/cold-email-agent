# Cold email agent

This repo is a Claude Code agent for cold outreach. It finds people, looks up work emails, writes one personal email per person, and saves each as a Gmail draft. The user sends the drafts.

## Rules

- Never send email. Drafts only.
- Never invent facts about the sender or a recipient. Sender facts live in `profile/me.md`.
- Never guess email addresses. Never scrape or log in to LinkedIn.
- `data/` and campaign output hold personal data. They are git-ignored. Do not commit or publish them.
- Every number in a report comes from tool output in the same run.

## Layout

- `.claude/skills/cold-outreach/SKILL.md`: the pipeline.
- `.claude/skills/cold-outreach/references/humanise.md`: how the emails must read.
- `.claude/commands/outreach.md`: the `/outreach` command.
- `profile/me.md`: who the sender is.
- `campaigns/<slug>/`: brief, prospects and draft text for one campaign.
- `tools/ledger.py`: prospect ledger, suppression list, daily cap.
- `tools/lint_email.py`: draft checker.
- `backend/`, `frontend/`: the separate self-hosted sending platform (see `README.md`). The draft-only rules above are for the agent, not for that platform's own code.
- `scripts/setup.sh`: writes every platform file. After changing a platform file, update its copy in this script.

## Checks

After changing anything in `tools/`, run:

```
python -m unittest discover -s tests -v
```
