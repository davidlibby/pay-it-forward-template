# Pay It Forward

A personal relationship system. Every week it finds articles, news and events that fit what each contact told you they care about, drafts a short "this made me think of you" email in your voice, and puts the drafts in Gmail for you to review. You send. It never does.

Value first: a real favor, not a check-in. Cadence is only a backstop, commitments are always tracked, and **silence beats a weak share**: if nothing good turns up for someone, they get nothing that week.

## What it will never do

These are enforced in code and covered by tests, not just written in prompts.

| Rule | How it's enforced |
|---|---|
| Never sends, posts, messages or makes intros | Gmail is wrapped in an allowlist (`pif/clients/gmail.py`): only creating drafts and reading mail get through. Send, insert, import, update, delete, settings and forwarding raise `NeverSendError` before any request is made. The Todoist client can only create tasks. No Slack, LinkedIn or social client exists. Claude Code's `.claude/settings.json` blocks LinkedIn; GETTING-STARTED.md shows how to also block your own connectors' send tools. |
| No LinkedIn | The HTTP client refuses `linkedin.com` and `lnkd.in`; LinkedIn links are dropped from search results. |
| No sensitive personal details | Health, family hardship, finances, politics and religion are filtered out at intake and again at save (`pif/safety.py`). Raw transcripts are never stored, only a hash. Voice notes that touch these topics or name anyone are dropped. |
| Secrets stay out of git | `.env` and `.env.google` are git-ignored; CI fails if a `.env` file is ever committed. On GitHub, keys live in encrypted Actions secrets. |
| `--dry-run` everywhere | Every write (Airtable, Gmail, Todoist, files) goes through one gate (`pif/effects.py`). In dry run it prints "Would …" and writes nothing. |

## How a week works

Every Monday at 6am ET (7am during daylight time), GitHub Actions runs `pif weekly`:

1. **Feedback.** Checks what happened to earlier drafts (reads Gmail only):
   - still in Drafts after 14 days → *skipped* (left where it is)
   - found in Sent → *sent*, or *edited* if you changed it noticeably
   - gone and not in Sent after 14 days → *deleted*
   - replies from the contact are noticed for 30 days
   - each contact's *last touch* follows your Sent mail

   When you edited a draft, Claude proposes up to 3 general style notes, which are added to `voice.md`.
2. **Monitor.** For each active contact, gathers the last 14 days from Claude web search on their topics, Google News, and any feeds in `sources.yaml`. It then:
   - removes duplicates, anything already shared with that contact, and old or undated items
   - has Claude score each item 1–5 against what *that person* said they care about
   - keeps only 4s and 5s; items that scored 3 are listed as near misses
3. **Select** (plain code, no AI):
   - skips contacts on *pause* and anyone shared with in the last 21 days
   - picks one best item per contact
   - caps the week at 5 drafts, in this priority: open commitments you owe, then strength 4–5, then 3, then the rest
4. **Draft.** Claude writes 2–4 plain sentences in your voice that name something the contact actually said, with the link.
   - Code checks every draft before it reaches Gmail: sentence count, the exact link, no question marks, no pitch or banned phrases ("hope you're well", "circle back", "let me know"…), and that the cited fact really is in the profile.
   - A draft that fails gets one rewrite, then it's skipped and logged.
   - Paywalled links are labelled "(paywalled)".
   - Strength-3+ contacts untouched for 6–8 weeks get a short light-touch note, but only when there's a real hook and room under the cap.
5. **Digest.** One Todoist task, *Review pay-it-forward drafts (N)*, in a "Pay It Forward" project. It holds:
   - links to each Gmail draft
   - overdue commitments
   - contacts going quiet
   - "wants to meet" matches in the news (flag only, no intros)
   - contacts missing an email
   - a 4-week summary

On the first Monday of each month, `pif monthly` adds a report to `reports/` and Todoist. It shows hit rate (drafts you sent) and reply rate by contact, source, topic and kind, with suggestions. Nothing changes on its own.

## Day to day

**After a call:** paste the transcript, Otter notes or Boardy email into Claude Code and ask for intake, or run:

```bash
uv run pif intake run notes.txt --label "Otter call"
```

You see the extracted profile, with inferred fields marked, commitments with due dates, and mutual-fit suggestions. Nothing is saved until you approve.

**Monday:** open the Todoist task, review each Gmail draft, edit if you like, send the good ones, delete the rest. The system learns from what you do.

**In Airtable:** set a contact's *Status* to `pause` to stop shares, or `archived` to drop them. Adjust *Strength* (1–5) as relationships change.

See [CHEATSHEET.md](CHEATSHEET.md) for every command.

## Setup

New here? Follow [GETTING-STARTED.md](GETTING-STARTED.md): it walks through every step. The short version:

1. **Python tooling:** install [uv](https://docs.astral.sh/uv/), then `uv sync`.
2. **Make it yours:** in `config.yaml`, set `owner` to your own name, sign-off, company and a one-line description. Prompts and drafts are written as that person, and every draft must end with your `sign_off`. Then replace `voice.md` with `voice.example.md` and edit the notes:
   ```bash
   cp voice.example.md voice.md
   ```
3. **Keys:** `cp .env.example .env`, then fill it in. Keep that file closed while running `pif auth google`.
   - **Anthropic:** API key.
   - **Airtable:** a personal access token limited to this base, with scopes `data.records:read/write` and `schema.bases:read/write`, plus the base ID. Then create the tables:
     ```bash
     uv run python scripts/setup_airtable.py --dry-run
     ```
     ```bash
     uv run python scripts/setup_airtable.py
     ```
   - **Gmail:** in Google Cloud, signed in as the account whose Gmail you'll use:
     1. Create a project and enable the Gmail API.
     2. Set up the OAuth consent screen. Audience **Internal** if you're on Google Workspace; **External** for a plain @gmail.com account (see GETTING-STARTED.md for the catch).
     3. Create a **Desktop app** client, and put its ID and secret in `.env`.
     4. Run `uv run pif auth google`. The refresh token goes to `.env.google`.
   - **Todoist:** Settings → Integrations → Developer → API token.
4. **Check:** `uv run pif auth check` makes read-only calls to all four services.
5. **GitHub:** a private repo. Add the secrets with:
   ```bash
   gh secret set -f .env
   ```
   ```bash
   gh secret set -f .env.google
   ```
   Run the order above, since `.env.google` holds the real Gmail token. Then run the *Weekly pay-it-forward* workflow once by hand; it's a dry run by default.

## Where things live

| Path | What |
|---|---|
| `config.yaml` | Who you are (`owner`) and every tunable rule: cooldown, cap, minimum score, search window, backstop weeks, models |
| `voice.md` | Your voice notes; the feedback loop appends learned notes here |
| `sources.yaml` | Extra RSS/Substack/podcast feeds, paywalled and blocked domains |
| `prompts/` | Every prompt sent to Claude, one file each |
| `pif/` | The code. `pipeline.py` is the weekly run, start there |
| `tests/` | One file per phase; run `uv run pytest -q` |
| `.github/workflows/` | CI, weekly and monthly schedules |
| `reports/` | Monthly reports (committed by the workflow) |
| `.pif/reports/`, `logs/` | Local run reports and plain-English logs (git-ignored; on GitHub they're kept 90 days as run files) |

Airtable has five tables: **Contacts**, **Commitments**, **Shares** (every draft and what happened to it), **Runs** (one row per run with its log) and **Sources**. Columns you add by hand are ignored by the code, not overwritten.

## Costs

The Claude API works out to roughly 10–15¢ per contact per week, mostly web search and scoring: about $15–20 a month at 30 contacts. This is an estimate, not a measurement. To cut it, run with `--no-web-search`, or set a cheaper scoring model in `config.yaml`.
