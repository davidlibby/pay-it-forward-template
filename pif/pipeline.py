"""The weekly run: feedback -> monitor -> select -> draft -> digest. And the monthly report."""

from __future__ import annotations

import json
from datetime import date

from pif.feedback import run_feedback

from pif import digest, drafter, monthly as monthly_report, voice
from pif.config import ROOT, Config
from pif.effects import Effects
from pif.log import RunLog
from pif.monitor.report import render as render_report
from pif.monitor.run import run_monitor
from pif.selector import select
from pif.store.base import Store


def _gmail():
    from pif.clients.gmail import Gmail
    return Gmail()


def _todoist():
    from pif.clients.todoist import Todoist
    return Todoist()


def weekly(store: Store, cfg: Config, log: RunLog, only_contact: str | None = None,
           use_web_search: bool = True, gmail_factory=_gmail, todoist_factory=_todoist,
           with_feedback: bool = True) -> str:
    today = date.today()
    if with_feedback:
        # First learn what happened to earlier drafts, so cooldowns, last_touch and the summary are current.
        fb = run_feedback(store, gmail_factory, log)
        voice.learn(fb.edits, cfg, store.effects, log)
    contacts = store.list_contacts()
    if only_contact:
        contacts = [c for c in contacts if only_contact.lower() in c.name.lower()]
    shares, commitments = store.list_shares(), store.list_commitments()
    log.say(f"Loaded {len(contacts)} contacts, {len(shares)} past shares, {len(commitments)} commitments.")

    mr = run_monitor(contacts, shares, cfg, log, use_web_search=use_web_search)
    sel = select(contacts, mr.kept, shares, commitments, today, cfg)
    drafted = drafter.create_drafts(sel.picks, sel.backstop, contacts, commitments, store,
                                    gmail_factory, cfg, log, sel.light_touch_slots)

    title, desc = digest.render(drafted, sel, mr.intro_flags, shares, today)
    if digest.needs_task(drafted, sel, mr.intro_flags):
        digest.post(title, desc, store.effects, todoist_factory, log)
    else:
        log.say("Nothing to review this week; no Todoist task created.")

    report = render_report(mr, sel, today, log.dry_run)
    if drafted:
        report += "\n## Draft text\n\n" + "\n\n".join(
            f"**To {d.contact_name}** ({d.kind.replace('_', '-')})\nSubject: {d.subject}\n\n```\n{d.body}\n```"
            for d in drafted)
    report += f"\n## Todoist digest\n\n**{title}**\n\n{desc}\n"
    out_dir = ROOT / ".pif" / "reports"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{log.run_id}.md").write_text(report)

    store.create_run({
        "run_id": log.run_id, "kind": "weekly", "dry_run": log.dry_run,
        "counts": json.dumps({"drafted": len(drafted), "picks": len(sel.picks), "held": len(sel.skipped),
                              "backstop": len(sel.backstop), "overdue": len(sel.overdue),
                              "intro_flags": len(mr.intro_flags)}),
        "summary": log.summary()[-90000:],
    })
    log.say(f"Weekly run finished: {len(drafted)} drafts. Report: .pif/reports/{log.run_id}.md")
    return report


def monthly(store: Store, cfg: Config, log: RunLog, todoist_factory=_todoist) -> str:
    today = date.today()
    title, body = monthly_report.render(store.list_shares(), store.list_contacts(), today)
    path = ROOT / "reports" / f"monthly-{today.strftime('%Y-%m')}.md"

    def _save():
        path.parent.mkdir(exist_ok=True)
        path.write_text(body)

    store.effects.write(f"save {path.relative_to(ROOT)}", _save)
    digest.post(title, body, store.effects, todoist_factory, log)
    store.create_run({"run_id": log.run_id, "kind": "monthly", "dry_run": log.dry_run, "summary": log.summary()})
    log.say("Monthly report finished.")
    return body
