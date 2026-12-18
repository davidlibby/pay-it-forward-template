"""CHIEF OF STAFF: one weekly Todoist task, "Review pay-it-forward drafts (N)", with links and flags."""

from __future__ import annotations

from collections import Counter
from datetime import date, datetime, timedelta, timezone
from typing import Callable

from pif.drafter import Drafted
from pif.log import RunLog
from pif.models import IntroFlag, Share
from pif.selector import Selection


def weekly_summary(shares: list[Share], today: date, days: int = 28) -> dict:
    since = datetime.combine(today - timedelta(days=days), datetime.min.time(), tzinfo=timezone.utc)
    recent = [s for s in shares if s.drafted_at and s.drafted_at >= since]
    c = Counter(s.status for s in recent)
    return {"drafted": len(recent), "sent": c["sent"], "edited": c["edited"], "skipped": c["skipped"],
            "deleted": c["deleted"], "awaiting": c["drafted"], "replies": sum(1 for s in recent if s.reply_received)}


def render(drafted: list[Drafted], sel: Selection, intro_flags: list[IntroFlag],
           shares: list[Share], today: date) -> tuple[str, str]:
    title = f"Review pay-it-forward drafts ({len(drafted)})"
    out = []
    if drafted:
        out.append("**Drafts waiting in Gmail** (review, edit, send yourself):")
        for d in drafted:
            label = "light touch" if d.kind == "light_touch" else d.title
            link = f"[open draft]({d.draft_link})" if d.draft_link else "open Gmail drafts"
            out.append(f"- {d.contact_name}: {label} ({link})")
    else:
        out.append("No drafts this week. Nothing cleared the bar.")

    if sel.overdue:
        out += ["", "**Overdue commitments:**"]
        for o in sel.overdue:
            who = "You owe" if o.owner == "me" else "Waiting on"
            out.append(f"- {who} {o.contact_name}: {o.description} (due {o.due})")

    drafted_ids = {d.contact_id for d in drafted}
    flagged = [b for b in sel.backstop if b.contact_id not in drafted_ids]
    if flagged:
        out += ["", "**Going quiet** (strength 3+, no touch in 6+ weeks, no good hook found):"]
        for b in flagged:
            out.append(f"- {b.contact_name}: {b.days_untouched} days")

    if intro_flags:
        out += ["", "**Wants-to-meet matches in the news** (flag only):"]
        for f in intro_flags:
            out.append(f"- For {f.contact_name}: [{f.title}]({f.url}). {f.note}")

    held = [s for s in sel.skipped if "no email" in s.reason]
    if held:
        out += ["", "**Missing email** (add in Airtable so next week can draft):"]
        out += [f"- {s.contact_name}" for s in held]

    s = weekly_summary(shares, today)
    out += ["", f"**Last 4 weeks:** {s['drafted']} drafted, {s['sent']} sent as-is, {s['edited']} sent edited, "
                f"{s['skipped']} skipped, {s['deleted']} deleted, {s['awaiting']} still waiting, {s['replies']} replies."]
    return title, "\n".join(out)


def needs_task(drafted: list[Drafted], sel: Selection, intro_flags: list[IntroFlag]) -> bool:
    return bool(drafted or sel.overdue or sel.backstop or intro_flags)


def post(title: str, description: str, effects, todoist_factory: Callable, log: RunLog) -> str | None:
    holder = {}

    def _do():
        td = todoist_factory()
        pid = td.find_project() or td.create_project()
        task = td.create_task(title, description, pid, due_string="today")
        holder["url"] = td.task_url(task["id"])
        return task

    effects.write(f"create Todoist task '{title}'", _do)
    if holder.get("url"):
        log.say(f"Todoist task created: {holder['url']}")
    return holder.get("url")
