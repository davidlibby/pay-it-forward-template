"""Monthly hit-rate report: what you actually sent, and what got replies, by contact, source, topic and kind.

Suggestions only: nothing changes on its own.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta, timezone

from pif.models import Contact, Share

MIN_FOR_SUGGESTION = 3


def _rates(rows: list[Share]) -> dict:
    drafted = len(rows)
    sent = sum(s.status in ("sent", "edited") for s in rows)
    edited = sum(s.status == "edited" for s in rows)
    replies = sum(bool(s.reply_received) for s in rows)
    waiting = sum(s.status == "drafted" for s in rows)
    return {"drafted": drafted, "sent": sent, "edited": edited, "replies": replies, "waiting": waiting,
            "hit": sent / drafted if drafted else 0.0, "reply": replies / sent if sent else 0.0}


def _table(title: str, groups: dict[str, list[Share]]) -> list[str]:
    out = [f"### By {title}", "", f"| {title.capitalize()} | Drafted | Sent | Edited | Replies | Hit rate | Reply rate |",
           "|---|---|---|---|---|---|---|"]
    for key, rows in sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        r = _rates(rows)
        out.append(f"| {key} | {r['drafted']} | {r['sent']} | {r['edited']} | {r['replies']} | "
                   f"{r['hit']:.0%} | {r['reply']:.0%} |")
    return out + [""]


def suggestions(groups: dict[str, dict[str, list[Share]]]) -> list[str]:
    out = []
    for dim, gs in groups.items():
        for key, rows in gs.items():
            r = _rates(rows)
            decided = r["drafted"] - r["waiting"]
            if decided >= MIN_FOR_SUGGESTION and r["sent"] == 0:
                out.append(f"{dim.capitalize()} '{key}': {decided} drafts, none sent. Consider dropping or narrowing it.")
            elif decided >= MIN_FOR_SUGGESTION and r["hit"] >= 0.75:
                out.append(f"{dim.capitalize()} '{key}': you sent {r['sent']} of {decided}. It's working; consider more like it.")
            if dim == "contact" and r["sent"] >= MIN_FOR_SUGGESTION and r["replies"] == 0:
                out.append(f"Contact '{key}': {r['sent']} sent, no replies. Consider a longer cooldown or pausing.")
    return out


def render(shares: list[Share], contacts: list[Contact], today: date, days: int = 30) -> tuple[str, str]:
    since = datetime.combine(today - timedelta(days=days), datetime.min.time(), tzinfo=timezone.utc)
    rows = [s for s in shares if s.drafted_at and s.drafted_at >= since]
    names = {c.id: c.name for c in contacts}
    month = today.strftime("%B %Y")
    title = f"Pay-it-forward monthly report ({month})"
    r = _rates(rows)
    out = [f"# {title}", "", f"Last {days} days, through {today.isoformat()}.", ""]
    if not rows:
        return title, "\n".join(out + ["No drafts in this period."])

    out += [f"**{r['drafted']} drafted · {r['sent']} sent ({r['edited']} with edits) · {r['replies']} replies · "
            f"{r['waiting']} still waiting.** Hit rate {r['hit']:.0%}, reply rate {r['reply']:.0%}.", ""]
    edited = [s.edit_similarity for s in rows if s.status == "edited" and s.edit_similarity is not None]
    if edited:
        out += [f"Average similarity of edited drafts to what you sent: {sum(edited) / len(edited):.2f} "
                "(1.00 = unchanged).", ""]

    groups: dict[str, dict[str, list[Share]]] = {"contact": defaultdict(list), "source": defaultdict(list),
                                                 "topic": defaultdict(list), "kind": defaultdict(list)}
    for s in rows:
        groups["contact"][names.get(s.contact_id, s.contact_id)].append(s)
        groups["source"][s.source or "(none)"].append(s)
        groups["topic"][s.matched_topic or "(none)"].append(s)
        groups["kind"][s.kind.replace("_", "-")].append(s)
    for dim, gs in groups.items():
        out += _table(dim, gs)

    sug = suggestions(groups)
    out += ["## Suggestions (nothing changes on its own)", ""]
    out += [f"- {x}" for x in sug] if sug else ["- Not enough data yet for suggestions (each needs 3+ decided drafts)."]
    return title, "\n".join(out) + "\n"
