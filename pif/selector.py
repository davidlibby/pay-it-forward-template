"""SELECTOR: pure code, no LLM. Decides who gets a share this week.

Rules (config.yaml -> selector, cadence_backstop):
- Status other than 'active' (e.g. 'pause') -> skipped.
- No email on file -> skipped (a draft needs a recipient).
- Cooldown: no share within `cooldown_days` of the last one. Drafted, sent and
  edited shares count; skipped or deleted drafts never reached them, so they don't.
  Also honors a `next_eligible` date set by hand in Airtable.
- One best item per contact (highest score, then most recent).
- Priority: open commitments the owner owes them > strength 4-5 > strength 3 > others;
  ties broken by score, then longest since last touch.
- Weekly cap: at most `weekly_cap` shares in total.
- Cadence backstop: strength 3+ contacts untouched for 6+ weeks who got nothing
  this week are flagged for a light-touch note (drafted in Phase 3 only if a slot is free).
"""

from __future__ import annotations

from datetime import date, datetime, timezone

from pydantic import BaseModel, Field

from pif.config import Config
from pif.models import Commitment, Contact, Scored, Share

_MIN = datetime.min.replace(tzinfo=timezone.utc)
COUNTS_FOR_COOLDOWN = {"drafted", "sent", "edited"}
TIER_NAMES = {0: "open commitment", 1: "strength 4-5", 2: "strength 3", 3: "other"}


class Pick(BaseModel):
    item: Scored
    tier: int
    tier_name: str


class Skip(BaseModel):
    contact_name: str
    reason: str
    best: Scored | None = None


class Backstop(BaseModel):
    contact_name: str
    contact_id: str
    days_untouched: int
    strength: int


class Overdue(BaseModel):
    contact_name: str
    owner: str
    description: str
    due: date


class Selection(BaseModel):
    picks: list[Pick] = Field(default_factory=list)
    skipped: list[Skip] = Field(default_factory=list)
    backstop: list[Backstop] = Field(default_factory=list)
    overdue: list[Overdue] = Field(default_factory=list)
    light_touch_slots: int = 0


def _d(x) -> date | None:
    if x is None:
        return None
    return x.date() if isinstance(x, datetime) else x


def last_share_date(contact_id: str, shares: list[Share]) -> date | None:
    dates = [
        _d(s.sent_at) or _d(s.drafted_at)
        for s in shares
        if s.contact_id == contact_id and s.status in COUNTS_FOR_COOLDOWN
    ]
    dates = [d for d in dates if d]
    return max(dates) if dates else None


def in_cooldown(contact: Contact, shares: list[Share], today: date, cooldown_days: int) -> tuple[bool, str]:
    if contact.next_eligible and contact.next_eligible > today:
        return True, f"not eligible until {contact.next_eligible}"
    last = last_share_date(contact.id, shares)
    if last is not None:
        days = (today - last).days
        if days < cooldown_days:
            return True, f"cooldown: last share {days} days ago (needs {cooldown_days})"
    return False, ""


def tier(contact: Contact, commitments: list[Commitment]) -> int:
    if any(c.contact_id == contact.id and c.owner == "me" and c.status == "open" for c in commitments):
        return 0
    if contact.strength >= 4:
        return 1
    if contact.strength == 3:
        return 2
    return 3


def select(contacts: list[Contact], kept: list[Scored], shares: list[Share],
           commitments: list[Commitment], today: date, cfg: Config) -> Selection:
    sel = Selection()
    by_id = {c.id: c for c in contacts}

    best: dict[str, Scored] = {}
    for s in kept:
        cur = best.get(s.contact_id)
        key = (s.score, s.candidate.published or _MIN)
        if cur is None or key > (cur.score, cur.candidate.published or _MIN):
            best[s.contact_id] = s

    eligible: list[tuple[tuple, Pick]] = []
    for cid, item in best.items():
        c = by_id.get(cid)
        if c is None:
            continue
        if c.status != "active":
            sel.skipped.append(Skip(contact_name=c.name, reason=f"status is '{c.status}'", best=item))
            continue
        if not c.email:
            sel.skipped.append(Skip(contact_name=c.name, reason="no email on file (add it in Airtable)", best=item))
            continue
        blocked, why = in_cooldown(c, shares, today, cfg.selector.cooldown_days)
        if blocked:
            sel.skipped.append(Skip(contact_name=c.name, reason=why, best=item))
            continue
        t = tier(c, commitments)
        days_untouched = (today - c.last_touch).days if c.last_touch else 10_000
        eligible.append(((t, -item.score, -days_untouched, c.name), Pick(item=item, tier=t, tier_name=TIER_NAMES[t])))

    eligible.sort(key=lambda x: x[0])
    cap = cfg.selector.weekly_cap
    for i, (_, pick) in enumerate(eligible):
        if i < cap:
            sel.picks.append(pick)
        else:
            sel.skipped.append(Skip(contact_name=pick.item.contact_name,
                                    reason=f"weekly cap of {cap} reached", best=pick.item))

    picked_ids = {p.item.contact_id for p in sel.picks}
    bs = cfg.cadence_backstop
    for c in contacts:
        if c.status != "active" or c.id in picked_ids or c.strength < bs.min_strength or not c.last_touch:
            continue
        days = (today - c.last_touch).days
        if days >= bs.untouched_min_days and not in_cooldown(c, shares, today, cfg.selector.cooldown_days)[0]:
            sel.backstop.append(Backstop(contact_name=c.name, contact_id=c.id, days_untouched=days, strength=c.strength))
    sel.backstop.sort(key=lambda b: (-b.strength, -b.days_untouched))
    sel.light_touch_slots = max(0, cap - len(sel.picks))

    for cm in commitments:
        if cm.status == "open" and cm.due and cm.due < today:
            c = by_id.get(cm.contact_id)
            sel.overdue.append(Overdue(contact_name=c.name if c else "?", owner=cm.owner,
                                       description=cm.description, due=cm.due))
    sel.overdue.sort(key=lambda o: o.due)
    return sel
