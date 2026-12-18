"""FEEDBACK: what happened to each draft. Reads Gmail only; never sends, edits or deletes anything there.

For each logged share:
- Draft still in Gmail -> still waiting; after 14 days it counts as "skipped" (the draft is left alone).
- Draft gone -> look in Sent for the message (same thread, or the item's URL, to that contact after it was
  drafted). Found: "sent" if the text is essentially unchanged, "edited" if you changed it
  (similarity under 0.85). Not found after 14 days: "deleted".
- Sent shares are checked for a reply from the contact for 30 days.
- Each contact's last_touch moves to the most recent email you sent them.
"""

from __future__ import annotations

import base64
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from difflib import SequenceMatcher
from typing import Callable

from pif.log import RunLog
from pif.models import Contact, Share
from pif.store.base import Store

EDIT_THRESHOLD = 0.85
DECIDE_AFTER_DAYS = 14
REPLY_WINDOW_DAYS = 30


@dataclass
class Edit:
    contact_name: str
    drafted: str
    sent: str
    similarity: float


@dataclass
class FeedbackResult:
    changes: dict[str, int] = field(default_factory=dict)
    edits: list[Edit] = field(default_factory=list)


# ---------- message helpers ----------

def _header(msg: dict, name: str) -> str:
    for h in msg.get("payload", {}).get("headers", []):
        if h.get("name", "").lower() == name.lower():
            return h.get("value", "")
    return ""


def plain_body(msg: dict) -> str:
    def walk(part):
        if part.get("mimeType") == "text/plain" and part.get("body", {}).get("data"):
            return base64.urlsafe_b64decode(part["body"]["data"] + "==").decode("utf-8", "replace")
        for p in part.get("parts", []) or []:
            got = walk(p)
            if got:
                return got
        return ""
    return walk(msg.get("payload", {}))


def strip_quoted(body: str) -> str:
    """Drop the quoted reply and the signature block Gmail adds below what you wrote."""
    out = []
    for line in body.splitlines():
        if re.match(r"^On .+wrote:\s*$", line) or line.startswith(">") or line.strip() == "--":
            break
        out.append(line)
    return "\n".join(out).strip()


def similarity(a: str, b: str) -> float:
    norm = lambda s: re.sub(r"\s+", " ", s).strip().lower()
    return round(SequenceMatcher(None, norm(a), norm(b)).ratio(), 2)


def _sent_time(msg: dict) -> datetime:
    return datetime.fromtimestamp(int(msg.get("internalDate", 0)) / 1000, tz=timezone.utc)


def _after(dt: datetime) -> str:
    return f"after:{int(dt.timestamp()) - 60}"


# ---------- the checks ----------

def find_sent(gmail, share: Share, email: str) -> dict | None:
    """The message you sent for this share, if any."""
    for ref in gmail.search(f"in:sent to:{email} {_after(share.drafted_at)}", max_results=25):
        msg = gmail.get_message(ref["id"])
        if "SENT" not in msg.get("labelIds", []):
            continue
        body = plain_body(msg)
        if share.thread_id and msg.get("threadId") == share.thread_id:
            return msg
        if share.kind == "share" and share.url and (share.url in body or share.canonical_url in body):
            return msg
    return None


def got_reply(gmail, share: Share, email: str) -> bool:
    since = share.sent_at or share.drafted_at
    if share.thread_id:
        thread = gmail.get_thread(share.thread_id)
        for m in thread.get("messages", []):
            if email.lower() in _header(m, "From").lower() and _sent_time(m) > since:
                return True
    return bool(gmail.search(f"from:{email} {_after(since)}", max_results=1))


def run_feedback(store: Store, gmail_factory: Callable, log: RunLog, now: datetime | None = None) -> FeedbackResult:
    now = now or datetime.now(timezone.utc)
    contacts = {c.id: c for c in store.list_contacts()}
    shares = store.list_shares()
    res = FeedbackResult()
    gmail = None

    def gm():
        nonlocal gmail
        if gmail is None:
            gmail = gmail_factory()
        return gmail

    def bump(k):
        res.changes[k] = res.changes.get(k, 0) + 1

    for s in shares:
        c = contacts.get(s.contact_id)
        if not c or not c.email or not s.drafted_at or not s.id:
            continue
        age = (now - s.drafted_at).days
        label = f"{c.name}: '{s.title[:50]}'"

        if s.status in ("drafted", "skipped") and age <= 60:
            draft = gm().get_draft(s.draft_id) if s.draft_id else None
            if draft is not None:
                if s.status == "drafted" and age >= DECIDE_AFTER_DAYS:
                    store.update_share(s.id, {"status": "skipped"}, label=label)
                    log.say(f"{c.name}: draft still unsent after {age} days; counted as skipped (left in Gmail).")
                    bump("skipped")
                continue
            msg = find_sent(gm(), s, c.email)
            if msg is None:
                if age >= DECIDE_AFTER_DAYS or s.status == "skipped":
                    store.update_share(s.id, {"status": "deleted"}, label=label)
                    log.say(f"{c.name}: draft was deleted without sending.")
                    bump("deleted")
                continue
            sent_text = strip_quoted(plain_body(msg))
            sim = similarity(s.draft_body or "", sent_text) if s.draft_body else None
            status = "edited" if sim is not None and sim < EDIT_THRESHOLD else "sent"
            store.update_share(s.id, {"status": status, "sent_at": _sent_time(msg), "edit_similarity": sim,
                                      "thread_id": msg.get("threadId")}, label=label)
            log.say(f"{c.name}: you sent it{' with edits' if status == 'edited' else ''}"
                    + (f" (similarity {sim:.2f})." if sim is not None else "."))
            bump(status)
            if status == "edited":
                res.edits.append(Edit(c.name, s.draft_body or "", sent_text, sim))
            s = s.model_copy(update={"status": status, "sent_at": _sent_time(msg), "thread_id": msg.get("threadId")})

        if s.status in ("sent", "edited") and not s.reply_received and s.sent_at \
                and (now - s.sent_at).days <= REPLY_WINDOW_DAYS:
            if got_reply(gm(), s, c.email):
                store.update_share(s.id, {"reply_received": True}, label=label)
                log.say(f"{c.name} replied to '{s.title[:50]}'.")
                bump("replies")

    # last_touch: the most recent email you sent each active contact
    for c in contacts.values():
        if not c.email or c.status != "active":
            continue
        refs = gm().search(f"in:sent to:{c.email}", max_results=1)
        if not refs:
            continue
        last = _sent_time(gm().get_message(refs[0]["id"])).date()
        if c.last_touch is None or last > c.last_touch:
            store.update_contact(c.id, {"last_touch": last}, label=c.name)
            bump("last_touch")

    if res.changes:
        log.say("Feedback: " + ", ".join(f"{v} {k}" for k, v in sorted(res.changes.items())) + ".")
    else:
        log.say("Feedback: no changes since last run.")
    return res
