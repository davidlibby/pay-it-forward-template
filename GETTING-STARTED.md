# Getting started

Pay It Forward helps you stay genuinely useful to your network. Each week it finds articles, news and events that match what each of your contacts told you they care about, writes a short "this made me think of you" email in your voice, and leaves it in your Gmail **Drafts**. You review and send. It never sends anything itself.

Your copy is entirely yours: your own contacts, keys and accounts. Nothing is shared with whoever gave you this template.

**Easiest way through this guide:** open your copy of the repo in [Claude Code](https://claude.com/claude-code) and say *"Help me set this up using GETTING-STARTED.md."* It will run the commands and walk you through the parts only you can do (creating accounts and keys).

## What you'll need

| | What for | Cost |
|---|---|---|
| A Mac, Linux or Windows computer | Setup, and adding contacts after calls | |
| GitHub account | Your private copy, and the weekly schedule | Free |
| Anthropic API key ([console.anthropic.com](https://console.anthropic.com)) | Searching, scoring and drafting | Roughly $15–20 a month at 30 contacts (an estimate) |
| Airtable account | Stores your contacts and what was shared | Free plan is enough to start |
| Google account with Gmail | Drafts land in your Gmail | Free |
| Todoist account | One weekly "review your drafts" task | Free |

Allow about an hour. The Gmail step takes the longest.

## 1. Make your own private copy

1. On this repo's GitHub page, click **Use this template → Create a new repository**.
2. Choose **Private**. Keep it private: it will hold your voice notes and monthly reports.
3. Copy it to your computer and install the tools:
   ```bash
   git clone https://github.com/<you>/<your-repo>.git
   ```
   ```bash
   cd <your-repo>
   ```
   Install [uv](https://docs.astral.sh/uv/getting-started/installation/), then:
   ```bash
   uv sync
   ```

## 2. Tell it who you are

Open `config.yaml` and fill in the `owner` section:

```yaml
owner:
  name: Pat Lee                 # your full name
  sign_off: Pat                 # every draft must end with this
  company: Acme Design          # optional; drafts will never pitch it
  about: "founder of Acme Design, a branding studio"   # optional, one line
```

Then open `voice.md` and rewrite the notes so they sound like you. Keep them short. The system adds to this file as it learns from how you edit its drafts.

## 3. Get your keys

Copy the example file, then fill in `.env` as you go. **Never commit `.env`** (it's already git-ignored).

```bash
cp .env.example .env
```

**Anthropic.** Create an API key at console.anthropic.com and add billing. Put it in `ANTHROPIC_API_KEY`.

**Airtable.**
1. Create a new, empty base called *Pay It Forward*. Copy its ID from the URL (it starts with `app`) into `AIRTABLE_BASE_ID`.
2. Create a personal access token at airtable.com/create/tokens, limited to that one base, with scopes `data.records:read`, `data.records:write`, `schema.bases:read`, `schema.bases:write`. Put it in `AIRTABLE_TOKEN`.
3. Create the tables. Look at the dry run first, then run it for real:
   ```bash
   uv run python scripts/setup_airtable.py --dry-run
   ```
   ```bash
   uv run python scripts/setup_airtable.py
   ```

**Gmail.** In [Google Cloud Console](https://console.cloud.google.com), signed in as the account whose Gmail you'll use:
1. Create a project, then enable the **Gmail API**.
2. Set up the **OAuth consent screen**:
   - On **Google Workspace** (a work or business email): choose audience **Internal**. This is the smooth path.
   - On a **plain @gmail.com** account: choose **External**, leave it in **Testing**, and add your own address as a test user. *The catch:* Google expires sign-ins for apps in Testing after about 7 days. You'd have to run `uv run pif auth google` again (and update the GitHub secret, step 5) before each weekly run. Workable for trying it out; a Workspace account is better for everyday use.
3. Under **Credentials**, create an **OAuth client ID** of type **Desktop app**. Put its ID and secret in `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET`.
4. Save and close `.env`, then sign in (this writes your token to `.env.google`):
   ```bash
   uv run pif auth google
   ```

The app can only create drafts and read mail. Sending is blocked in the code.

**Todoist.** Settings → Integrations → Developer → copy the API token into `TODOIST_API_TOKEN`.

**Check everything** (read-only):
```bash
uv run pif auth check
```

## 4. Add contacts and try a run

After a call, paste the transcript or your notes into a file and run intake. You see the profile it extracted and nothing is saved until you approve:

```bash
uv run pif intake run notes.txt --label "notes"
```

Once you have a few contacts, do a dry run of the weekly job. It prints what it *would* draft and writes nothing:

```bash
uv run pif weekly --dry-run
```

When the dry run looks right, run it for real and check your Gmail Drafts:

```bash
uv run pif weekly
```

## 5. Put it on a weekly schedule (optional)

Your private GitHub repo can run it every Monday morning for you. Add your keys as encrypted Actions secrets, using the [GitHub CLI](https://cli.github.com):

```bash
gh secret set -f .env
```
```bash
gh secret set -f .env.google
```

The schedule is in `.github/workflows/weekly.yml` (`cron`, in UTC; it's set for 6am US Eastern). Change it to suit your time zone. Run the *Weekly pay-it-forward* workflow once by hand from the **Actions** tab; manual runs are dry runs by default.

## Extra safety in Claude Code (optional)

If you've connected Gmail, Slack or other tools to Claude, you can stop Claude Code from ever using their send tools while it works in this repo. Add their tool names to the `deny` list in `.claude/settings.json`, for example `mcp__<your-gmail-connector-id>__send_message`. Ask Claude Code: *"Add my connectors' send tools to the deny list in .claude/settings.json."*

## Day to day

- **After a call:** run intake (step 4), or paste the notes into Claude Code and ask for intake.
- **Monday:** open the Todoist task, review each draft in Gmail, edit if you like, send the good ones, delete the rest. It learns from what you do.
- **In Airtable:** set a contact's *Status* to `pause` to stop shares, or `archived` to drop them. Adjust *Strength* (1–5) as relationships change.

See [README.md](README.md) for how it works and [CHEATSHEET.md](CHEATSHEET.md) for every command.
