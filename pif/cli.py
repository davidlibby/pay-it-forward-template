"""`pif` command line. Every command supports --dry-run (prints what it would do, writes nothing)."""

from __future__ import annotations

import sys
from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table

from pif import intake as intake_mod
from pif.clients.claude import ClaudeError
from pif.config import load_config
from pif.effects import Effects
from pif.log import RunLog

app = typer.Typer(no_args_is_help=True, help="Pay It Forward: drafts and tasks only. Never sends.")


@app.callback()
def _require_owner(ctx: typer.Context):
    """Stop before any real work until config.yaml says who this copy belongs to."""
    if ctx.invoked_subcommand not in (None, "auth") and load_config().owner.name.strip() in ("", "Your Name"):
        console.print("[red]Set your name first:[/red] fill in `owner` in config.yaml (see GETTING-STARTED.md, step 2).")
        raise typer.Exit(1)
intake_app = typer.Typer(no_args_is_help=True, help="Turn a call transcript or notes into a contact profile.")
app.add_typer(intake_app, name="intake")
console = Console()

DRY = typer.Option(False, "--dry-run", help="Show what would happen; write nothing.")


def _store(fx: Effects, offline: bool = False):
    if offline:
        from pif.store.memory_store import MemoryStore
        return MemoryStore(fx)
    from pif.store.airtable_store import AirtableStore
    return AirtableStore(fx)


def _read_source(source: str) -> str:
    text = sys.stdin.read() if source == "-" else Path(source).read_text()
    if not text.strip():
        raise typer.BadParameter("The source is empty.")
    return text


def show_draft(d: intake_mod.IntakeDraft) -> None:
    c = d.contact
    inf = set(c.inferred_fields)

    def row(t, label, attr, value):
        mark = " [yellow](inferred)[/yellow]" if attr in inf else ""
        t.add_row(label, (str(value) if value not in (None, "", []) else "[dim]—[/dim]") + mark)

    t = Table(title=f"Contact profile: {c.name}", show_header=False, title_justify="left")
    t.add_column(style="bold cyan", no_wrap=True)
    t.add_column()
    for label, attr in [("Name", "name"), ("Email", "email"), ("Company", "company"), ("Role", "role"),
                        ("Location", "location"), ("How met", "how_met"), ("Date met", "date_met"),
                        ("What they sell", "what_they_sell"), ("ICP", "icp"), ("Wants to meet", "wants_to_meet")]:
        row(t, label, attr, getattr(c, attr))
    row(t, "Topics", "topics", "\n".join(f"• {x}" for x in c.topics))
    row(t, "Strength", "strength", f"{c.strength}/5: {d.strength_reason}")
    row(t, "Referral terms", "referral_terms", c.referral_terms)
    row(t, "Light personal", "light_personal", "\n".join(f"• {x}" for x in c.light_personal))
    console.print(t)

    if d.commitments:
        ct = Table(title="Commitments", title_justify="left")
        for col in ("#", "Owner", "Commitment", "Due"):
            ct.add_column(col)
        for i, cm in enumerate(d.commitments, 1):
            due = f"{cm.due}" + (" [yellow](inferred)[/yellow]" if cm.due_inferred else "")
            ct.add_row(str(i), load_config().owner.first if cm.owner == "me" else c.name.split()[0], cm.description, due)
        console.print(ct)
    else:
        console.print("[dim]No commitments found.[/dim]")

    if d.mutual_fit:
        console.print("[bold]Possible mutual fits (suggestions only; nothing is drafted):[/bold]")
        for m in d.mutual_fit:
            console.print(f"  • {m.contact_name}: {m.reason}")
    if d.sensitive_removed:
        console.print(f"[magenta]Left out sensitive details ({', '.join(d.sensitive_removed)}). Not stored.[/magenta]")
    for w in d.warnings:
        console.print(f"[yellow]! {w}[/yellow]")


def _edit(d: intake_mod.IntakeDraft) -> intake_mod.IntakeDraft:
    editable = ["name", "email", "company", "role", "location", "how_met", "date_met", "what_they_sell",
                "icp", "wants_to_meet", "topics", "strength", "referral_terms", "light_personal", "status"]
    field = typer.prompt(f"Field to edit ({', '.join(editable)})").strip()
    if field not in editable:
        console.print("[red]Unknown field.[/red]")
        return d
    raw = typer.prompt("New value (lists: separate with ';')")
    value = [x.strip() for x in raw.split(";") if x.strip()] if field in ("topics", "light_personal") else raw
    data = d.contact.model_dump()
    data[field] = value
    inferred = [f for f in d.contact.inferred_fields if f != field]  # you stated it, so it's no longer inferred
    data["inferred_fields"] = inferred
    try:
        contact = type(d.contact).model_validate(data)
    except Exception as e:  # pydantic validation message is clear enough
        console.print(f"[red]{e}[/red]")
        return d
    return intake_mod.apply_safety(d.model_copy(update={"contact": contact}))


@intake_app.command("run")
def intake_run(
    source: str = typer.Argument(..., help="Path to transcript/notes, or - to read from stdin"),
    label: str = typer.Option("notes", "--label", help="Short source label, e.g. 'Boardy email', 'Otter call'"),
    hint: str = typer.Option("", "--hint", help="Extra context, e.g. 'met at SaaStr' or 'intro from Boardy'"),
    dry_run: bool = DRY,
    offline: bool = typer.Option(False, "--offline", help="Use an empty in-memory store instead of Airtable"),
):
    """Extract a profile, show it, and save only after you approve."""
    cfg = load_config()
    log = RunLog("intake", dry_run)
    fx = Effects(dry_run, log)
    store = _store(fx, offline)
    try:
        d = intake_mod.prepare(_read_source(source), store, cfg, log, label, hint)
    except ClaudeError as e:
        log.say(f"Stopped: {e}")
        raise typer.Exit(1)

    while True:
        show_draft(d)
        drop_hint = ", [x]N drop commitment N" if d.commitments else ""
        choice = typer.prompt(f"[a]pprove and save, [e]dit a field{drop_hint}, [d]iscard").strip().lower()
        if choice == "a":
            try:
                intake_mod.save(d, store, log)
            except ValueError as e:
                log.say(f"Not saved: {e}")
                raise typer.Exit(1)
            break
        if choice == "e":
            d = _edit(d)
        elif choice.startswith("x") and choice[1:].strip().isdigit():
            n = int(choice[1:].strip())
            if 1 <= n <= len(d.commitments):
                d.commitments.pop(n - 1)
        elif choice == "d":
            log.say("Discarded. Nothing saved.")
            break


@intake_app.command("extract")
def intake_extract(
    source: str = typer.Argument(..., help="Path to transcript/notes, or - for stdin"),
    label: str = typer.Option("notes", "--label"),
    hint: str = typer.Option("", "--hint"),
    out: Path = typer.Option(None, "--out", help="Where to write the draft JSON"),
    offline: bool = typer.Option(False, "--offline"),
):
    """Extract a profile to a draft JSON file for review (saves nothing to Airtable)."""
    cfg = load_config()
    log = RunLog("intake", dry_run=True)
    store = _store(Effects(True, log), offline)
    try:
        d = intake_mod.prepare(_read_source(source), store, cfg, log, label, hint)
    except ClaudeError as e:
        log.say(f"Stopped: {e}")
        raise typer.Exit(1)
    p = intake_mod.write_draft_file(d, out)
    show_draft(d)
    console.print(f"\nDraft written to {p}. Review/edit it, then: pif intake save {p}")


@intake_app.command("show")
def intake_show(path: Path):
    """Show a saved draft file."""
    show_draft(intake_mod.read_draft_file(path))


@intake_app.command("save")
def intake_save(
    path: Path,
    dry_run: bool = DRY,
    offline: bool = typer.Option(False, "--offline"),
    allow_duplicate: bool = typer.Option(False, "--allow-duplicate"),
):
    """Save an approved draft file to Airtable (re-checks it for sensitive details first)."""
    log = RunLog("intake", dry_run)
    fx = Effects(dry_run, log)
    d = intake_mod.read_draft_file(path)
    show_draft(intake_mod.apply_safety(d))
    try:
        intake_mod.save(d, _store(fx, offline), log, allow_duplicate)
    except ValueError as e:
        log.say(f"Not saved: {e}")
        raise typer.Exit(1)
    if not dry_run:
        path.unlink()  # the draft held transcript-derived data; don't leave it lying around
        log.say(f"Removed draft file {path.name}.")


@app.command("monitor")
def monitor(
    dry_run: bool = DRY,
    contact: str = typer.Option(None, "--contact", help="Only this contact (name contains)"),
    web_search: bool = typer.Option(True, "--web-search/--no-web-search", help="Also use Claude web search"),
    paywall_check: bool = typer.Option(True, "--paywall-check/--no-paywall-check",
                                       help="Fetch kept pages to detect paywalls"),
):
    """Find items for each contact, score them, and choose this week's shares. Report only; drafts nothing (use `pif weekly`)."""
    import json
    from datetime import date

    from pif.config import ROOT
    from pif.monitor.report import render
    from pif.monitor.run import run_monitor
    from pif.selector import select

    cfg = load_config()
    log = RunLog("monitor", dry_run)
    fx = Effects(dry_run, log)
    store = _store(fx)
    contacts = store.list_contacts()
    if contact:
        contacts = [c for c in contacts if contact.lower() in c.name.lower()]
    shares = store.list_shares()
    commitments = store.list_commitments()
    log.say(f"Loaded {len(contacts)} contacts, {len(shares)} past shares, {len(commitments)} commitments.")

    mr = run_monitor(contacts, shares, cfg, log, use_web_search=web_search, check_paywall_pages=paywall_check)
    sel = select(contacts, mr.kept, shares, commitments, date.today(), cfg)
    report = render(mr, sel, date.today(), dry_run)

    out_dir = ROOT / ".pif" / "reports"
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{log.run_id}.md"
    path.write_text(report)  # local file only (gitignored); not an external write
    console.print(report)
    log.say(f"Report saved to {path.relative_to(ROOT)}. {len(sel.picks)} picks, {len(sel.skipped)} held back.")

    store.create_run({
        "run_id": log.run_id, "kind": "monitor", "dry_run": dry_run,
        "counts": json.dumps({"picks": len(sel.picks), "held": len(sel.skipped), "kept": len(mr.kept),
                              "intro_flags": len(mr.intro_flags), "backstop": len(sel.backstop)}),
        "summary": log.summary()[-90000:],
    })


@app.command("weekly")
def weekly(
    dry_run: bool = DRY,
    contact: str = typer.Option(None, "--contact", help="Only this contact (name contains)"),
    web_search: bool = typer.Option(True, "--web-search/--no-web-search"),
):
    """The weekly run: find, select, create Gmail DRAFTS, post one Todoist digest. Never sends."""
    from pif.pipeline import weekly as run_weekly

    cfg = load_config()
    log = RunLog("weekly", dry_run)
    store = _store(Effects(dry_run, log))
    report = run_weekly(store, cfg, log, only_contact=contact, use_web_search=web_search)
    console.print(report)


@app.command("feedback")
def feedback(dry_run: bool = DRY):
    """Check what happened to past drafts (sent, edited, deleted, replies). Reads Gmail only."""
    from pif import voice
    from pif.feedback import run_feedback
    from pif.pipeline import _gmail

    log = RunLog("feedback", dry_run)
    store = _store(Effects(dry_run, log))
    fb = run_feedback(store, _gmail, log)
    voice.learn(fb.edits, load_config(), store.effects, log)


@app.command("monthly")
def monthly(dry_run: bool = DRY):
    """Hit-rate and reply-rate report for the last 30 days; saved to reports/ and posted as a Todoist task."""
    from pif.pipeline import monthly as run_monthly

    log = RunLog("monthly", dry_run)
    store = _store(Effects(dry_run, log))
    console.print(run_monthly(store, load_config(), log))


auth_app = typer.Typer(no_args_is_help=True, help="Connect Gmail and check connections.")
app.add_typer(auth_app, name="auth")


@auth_app.command("google")
def auth_google():
    """One-time: approve Gmail access in your browser; saves the refresh token to .env."""
    from pif.clients.google_auth import run_flow
    email = run_flow()
    console.print(f"Gmail connected for {email}. Token saved to .env.google (git-ignored; no need to open it).")


@auth_app.command("check")
def auth_check():
    """Read-only check that Claude, Airtable, Gmail and Todoist credentials work."""
    import io

    def ok(name, fn):
        try:
            console.print(f"[green]✓[/green] {name}: {fn()}")
        except Exception as e:  # report every failure, keep checking the rest
            console.print(f"[red]✗[/red] {name}: {e.__class__.__name__}: {str(e)[:160]}")

    def claude_ok():
        from pif.clients import claude
        claude.client().models.retrieve(load_config().models.drafting)
        return "API key works"

    def airtable_ok():
        from pif.store.airtable_store import AirtableStore
        s = AirtableStore(Effects(True, RunLog("check", True, to_file=False, stream=io.StringIO())))
        return f"{len(s.list_contacts())} contacts"

    def gmail_ok():
        from pif.clients.gmail import Gmail
        return f"connected as {Gmail().profile_email()} (drafts + read only)"

    def todoist_ok():
        from pif.clients.todoist import Todoist
        pid = Todoist().find_project()
        return "project 'Pay It Forward' found" if pid else "token works; project will be created on first live run"

    for n, f in [("Claude", claude_ok), ("Airtable", airtable_ok), ("Gmail", gmail_ok), ("Todoist", todoist_ok)]:
        ok(n, f)


if __name__ == "__main__":
    app()
