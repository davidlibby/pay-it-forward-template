# Pay It Forward cheat sheet

Run these from `~/code/pay-it-forward`. Add `--dry-run` to any command to see what it would do without writing anything.

## Every week (Monday, automatic)
1. Open the Todoist task **Review pay-it-forward drafts (N)**.
2. Click each draft link and read the draft. Edit, send or delete it in Gmail.
3. Handle anything listed under overdue commitments, going quiet, wants-to-meet or missing email.

Whatever you send, edit or delete is picked up the next Monday.

## After a call
In Claude Code, paste the transcript or notes and say "run intake". Or run it yourself:
```bash
uv run pif intake run notes.txt --label "Otter call" --hint "intro from Boardy"
```
Review the profile, approve or edit it, and only then is it saved.

## Commands
| Do this | Command |
|---|---|
| Full weekly run now | `uv run pif weekly` |
| Same, preview only | `uv run pif weekly --dry-run` |
| One contact only | `uv run pif weekly --dry-run --contact "Jordan"` |
| Skip web search (cheaper) | `uv run pif weekly --no-web-search` |
| See what turns up, draft nothing | `uv run pif monitor --dry-run` |
| Check what happened to drafts | `uv run pif feedback` |
| Monthly report now | `uv run pif monthly --dry-run` |
| Check all connections (read-only) | `uv run pif auth check` |
| Reconnect Gmail | `uv run pif auth google` |
| Run the tests | `uv run pytest -q` |

## In Airtable (Contacts table)
- **Status:** `active`, `pause` (no shares for now) or `archived`.
- **Strength 1–5:** 1 met once · 2 friendly · 3 real rapport · 4 active mutual help · 5 close ally.
- **Email:** without one, a contact is never drafted, only flagged.
- **Next eligible:** set automatically to 21 days after a draft.

## On GitHub (your private copy of this repo)
- **Run by hand:** Actions → *Weekly pay-it-forward* → Run workflow. Untick **Dry run** for a real run.
- **Logs and reports:** open the run and scroll to its saved files, kept for 90 days.
- **Changed a key?** Update `.env`, then run `gh secret set -f .env`, then `gh secret set -f .env.google`.

## Tuning (`config.yaml`)
| Setting | Default | Meaning |
|---|---|---|
| `cooldown_days` | 21 | Days between shares to the same person |
| `weekly_cap` | 5 | Most drafts per week, light-touch included |
| `min_score` | 4 | Relevance needed to draft (1–5) |
| `window_days` | 14 | How recent items must be |
| `paywall_policy` | label | `label` adds "(paywalled)"; `skip` drops them |
| `untouched_min_days` / `untouched_max_days` | 42 / 56 | When a strength-3+ contact counts as going quiet |

Your voice notes live in `voice.md`. Extra feeds go in `sources.yaml`.

## If something breaks
- **"Missing X":** a key is empty in `.env`. Close TextEdit before running commands that save keys.
- **Gmail errors:** run `uv run pif auth google` again, then `gh secret set -f .env.google`.
- **No drafts this week:** read *Near misses* in the run report. Silence beats a weak share.
