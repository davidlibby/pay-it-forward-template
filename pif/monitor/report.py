"""Plain-English weekly monitor report (markdown)."""

from __future__ import annotations

from datetime import date

from pif.monitor.run import MonitorResult
from pif.selector import Selection


def _item(s) -> str:
    c = s.candidate
    flags = []
    if c.paywalled:
        flags.append("paywalled")
    if c.via_google_news:
        flags.append("Google News link")
    flag = f" _({', '.join(flags)})_" if flags else ""
    when = c.published.date().isoformat() if c.published else "?"
    return f"[{c.title}]({c.url}) ({c.source}, {when}){flag}"


def render(mr: MonitorResult, sel: Selection, today: date, dry_run: bool) -> str:
    out = [f"# Pay It Forward: weekly monitor, {today.isoformat()}", ""]
    if dry_run:
        out += ["_Dry run: nothing was written to Airtable, Gmail or Todoist._", ""]

    out += [f"## Would draft this week ({len(sel.picks)})", ""]
    if not sel.picks:
        out += ["Nothing cleared the bar this week. Silence beats a weak share.", ""]
    for p in sel.picks:
        s = p.item
        out += [f"- **{s.contact_name}** ({p.tier_name}), score {s.score}: {_item(s)}",
                f"  - Why: {s.reason}" + (f" (topic: {s.matched_topic})" if s.matched_topic else "")]
    out.append("")

    if sel.skipped:
        out += ["## Held back", ""]
        for sk in sel.skipped:
            line = f"- **{sk.contact_name}**: {sk.reason}"
            if sk.best:
                line += f". Best item: {_item(sk.best)}, score {sk.best.score}"
            out.append(line)
        out.append("")

    others = [s for s in mr.kept if all(s is not p.item for p in sel.picks)
              and all(sk.best is not s for sk in sel.skipped)]
    if others:
        out += ["## Other 4–5 items found (not chosen: one per contact)", ""]
        for s in sorted(others, key=lambda s: (s.contact_name, -s.score)):
            out.append(f"- {s.contact_name}, score {s.score}: {_item(s)}. {s.reason}")
        out.append("")

    if mr.near_misses:
        out += ["## Near misses (scored one below the bar; not drafted)", ""]
        for s in sorted(mr.near_misses, key=lambda s: s.contact_name):
            out.append(f"- {s.contact_name}, score {s.score}: {_item(s)}. {s.reason}")
        out.append("")

    if mr.intro_flags:
        out += ["## Wants-to-meet matches in the news (flag only; no intros)", ""]
        for f in mr.intro_flags:
            out.append(f"- For **{f.contact_name}**: [{f.title}]({f.url}): {f.note}")
        out.append("")

    if sel.backstop:
        out += ["## Cadence backstop (strength 3+, no touch in 6+ weeks)", ""]
        for b in sel.backstop:
            out.append(f"- **{b.contact_name}** (strength {b.strength}): {b.days_untouched} days since last touch")
        out += [f"", f"Light-touch slots free under the weekly cap: {sel.light_touch_slots}.", ""]

    if sel.overdue:
        out += ["## Overdue commitments", ""]
        for o in sel.overdue:
            who = "You owe" if o.owner == "me" else "They owe"
            out.append(f"- {who} **{o.contact_name}**: {o.description} (due {o.due})")
        out.append("")

    out += ["## Funnel by contact", "", "| Contact | Found | Old/undated | Dupes | Already shared | Scored | Kept 4–5 |",
            "|---|---|---|---|---|---|---|"]
    for name, c in mr.stats.items():
        out.append(f"| {name} | {c['found']} | {c['too_old_or_undated']} | {c['duplicates']} | "
                   f"{c['already_shared']} | {c['scored']} | {c['kept']} |")
    out.append("")
    return "\n".join(out)
