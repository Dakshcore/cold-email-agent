# Cold email agent

Two halves, one set of rules.

1. `outreach/`: the tool you actually run. `outreach find|draft|send|followup|sync`. Ten emails at a
   time, from your own Gmail. See `README.md`.
2. `.claude/`: the same pipeline as a Claude Code skill, for driving it with MCP tools instead of
   the CLI (`/outreach`). Both halves lint drafts with `tools/lint_email.py`.

`platform/` is the self-hosted sending platform. It is not part of the ten-a-day workflow.

## Rules

- Never send email without an explicit `send --yes` from the user.
- Never invent facts about the sender or a recipient. Sender facts live in `profile/me.md`; recipient
  facts live in `research` output with a source URL.
- Never guess email addresses. Addresses come from a page that publishes them, a CSV the user made,
  or Hunter when a key is set.
- Never scrape or log in to LinkedIn.
- `data/` and `campaigns/*/` hold personal data. They are git-ignored. Do not commit or publish them.
- Every number in a report comes from tool output in the same run.
- A draft that fails the claim check or the linter is rejected, never silently replaced by a template.

## Layout

- `outreach/cli.py`: the commands. `people`, `research`, `rank`, `write`, `gmail`: one job each.
- `tools/ledger.py`: the CSV ledger, suppression list, daily cap.
- `tools/lint_email.py`: the draft linter, shared by both halves.
- `profile/me.md`: who the sender is. `campaigns/<slug>/`: one campaign.
- `platform/`: the sending platform and its own README.

## Checks

```bash
python -m unittest discover -s tests -v
cd platform/backend && python -m pytest tests -q
```
