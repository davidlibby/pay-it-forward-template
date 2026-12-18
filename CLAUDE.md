# Pay It Forward: rules for working in this repo

The owner (set in `config.yaml` under `owner`) uses this to stay useful to their network: it finds things worth sharing, drafts emails, and leaves the sending to them. Read README.md for how it works. If `owner.name` is still "Your Name", help the user through GETTING-STARTED.md first.

## Hard rules (never relax these, even if asked casually)

- **Never send.** No email, post, message, LinkedIn connection or intro, by any route: code, connector tools, scripts or the browser. The system creates Gmail **drafts** and Todoist **tasks** only. Don't add a method that sends, and don't widen `ALLOWED` in `pif/clients/gmail.py` beyond drafts.create and reads.
- **No LinkedIn** fetching, scraping or automation.
- **No sensitive personal details** stored anywhere: health, family hardship, finances, politics, religion, even when a transcript mentions them. Don't weaken `pif/safety.py`; add terms, don't remove them. Don't keep raw transcripts.
- **Secrets** live in `.env` and `.env.google` (git-ignored) and in GitHub Actions secrets. Never print, log, paste or commit their values; check them by presence only.
- **Every external write goes through `Effects.write`** (`pif/effects.py`), so `--dry-run` writes nothing. New commands need `--dry-run`.
- **Ask, don't guess**, when anything is unclear.

## Working here

- Run commands with `uv`. On this Mac, a fresh shell may not have it on PATH, so use `~/.local/bin/uv` (and `~/.local/bin/gh`).
- Tests: `uv run pytest -q`. They must pass before any commit. Keep the never-send, cooldown, cap, dedupe and dry-run tests green; extend them when you touch those areas.
- Before any live run against real data, do a `--dry-run` first, show the user the output, and wait for their OK.
- Tunable numbers belong in `config.yaml`, prompts in `prompts/`, voice in `voice.md`. Don't hard-code them.
- Selection (cooldown, cap, priority) is plain code in `pif/selector.py`, never an LLM call.
- Claude calls go through `pif/clients/claude.py`: structured output, refusal fallbacks, timeouts and a network retry. Model IDs come from `config.yaml`.
- Airtable field names are defined once in `pif/store/schema.py`. To add a field, add it there, then run `scripts/setup_airtable.py --dry-run` and then live. The script only adds; it never deletes or renames.
- Logs are plain English ("Skipped Dana: cooldown, last share 9 days ago"). Keep new messages that way.
- Don't edit `.env` while TextEdit has it open: TextEdit's save overwrites changes made by other programs.

## Intake

Use the `intake` subagent (`.claude/agents/intake.md`) for transcripts and notes. Show the user the full profile and save only after they approve. Mutual-fit matches are suggestions; never draft or make intros.

## Git and GitHub

- Keep your copy of this repo private (it ends up holding your voice notes and reports). Branch `main`. Commit and push only when the user asks.
- Scheduled workflows may commit `voice.md` (weekly) and `reports/` (monthly); pull before pushing.
- Manual workflow runs default to dry run.
