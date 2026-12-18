"""DRAFTER: writes Gmail DRAFTS in the owner's voice (config.yaml `owner`). Never sends.

Claude writes the text; code checks it (lint) before anything reaches Gmail:
2-4 sentences, plain text, the exact URL present, no question marks, no
banned or pitchy phrases, and the profile fact it cites must really be in
the profile. A draft that fails is rewritten once with the problems listed,
then skipped and logged.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Callable, Literal, Optional
from urllib.parse import urlparse

from pydantic import BaseModel, Field

from pif.clients import claude
from pif.config import ROOT, Config, load_config, prompt
from pif.log import RunLog
from pif.models import Candidate, Commitment, Contact, Share
from pif.monitor.canonical import canonical_url, dedupe_key, title_key
from pif.store.base import Store

RefField = Literal["topics", "wants_to_meet", "what_they_sell", "icp", "light_personal", "commitments", "role"]

BANNED = [
    "hope you're well", "hope you are well", "hope this finds you", "hope all is well", "hope you had",
    "circle back", "touch base", "touching base", "checking in", "check in", "quick call", "hop on a call",
    "jump on a call", "let me know", "would love to", "let's connect", "pick your brain", "any interest",
    "worth a chat", "happy to help", "our services", "we can help", "following up",
    "reaching out", "synergy", "circle up", "no pressure", "thoughts?", "per my last",
    "the summary says", "this article claims", "apparently",
]
MARKDOWN = re.compile(r"(\*\*|__|^#+\s|\]\(|^\s*[-*•]\s)", re.M)


class DraftOut(BaseModel):
    subject: str
    body: str
    referenced_field: RefField
    referenced_quote: str = Field(description="Exact words from that profile field")
    skip: bool = False
    skip_reason: Optional[str] = None


class Drafted(BaseModel):
    contact_name: str
    contact_id: str
    kind: Literal["share", "light_touch"]
    subject: str
    body: str
    title: str
    url: Optional[str] = None
    draft_link: Optional[str] = None
    share_id: Optional[str] = None


def _field_text(contact: Contact, commitments: list[Commitment], field: str) -> str:
    if field == "commitments":
        return " ".join(c.description for c in commitments if c.contact_id == contact.id)
    v = getattr(contact, field, None)
    return " ".join(v) if isinstance(v, list) else (v or "")


def reference_is_real(contact: Contact, commitments: list[Commitment], field: str, quote: str) -> bool:
    """At least 60% of the quote's meaningful words must appear in that profile field."""
    words = [w for w in re.findall(r"[a-z0-9+]{3,}", quote.lower())]
    if not words:
        return False
    text = _field_text(contact, commitments, field).lower()
    return sum(1 for w in words if w in text) / len(words) >= 0.6


def _sign_off(sign_off: str | None) -> str:
    return (sign_off or load_config().owner.first).strip()


def banned_phrases(company: str | None = None) -> list[str]:
    """BANNED plus "<company> can", so drafts never pitch the owner's business."""
    company = load_config().owner.company if company is None else company
    return BANNED + ([f"{company.strip().lower()} can"] if company.strip() else [])


def count_sentences(body: str, sign_off: str | None = None) -> int:
    lines = [l.strip() for l in body.strip().splitlines() if l.strip()]
    if lines and re.match(r"^(hi|hey|hello)\b.*,$", lines[0], re.I):
        lines = lines[1:]  # greeting
    if lines and re.fullmatch(r"[-–—\s]*" + re.escape(_sign_off(sign_off)) + r"\.?", lines[-1], re.I):
        lines = lines[:-1]  # sign-off
    text = " ".join(l for l in lines if not re.fullmatch(r"https?://\S+(\s*\(paywalled\))?", l))
    text = re.sub(r"https?://\S+", "URL", text)
    text = re.sub(r"\b(e\.g|i\.e|vs|Mr|Ms|Dr|Inc|Co)\.", r"\1", text)
    return len([s for s in re.split(r"(?<=[.!])\s+", text.strip()) if re.search(r"[A-Za-z]", s)])


def lint(out: DraftOut, url: str | None, paywalled: bool, contact: Contact,
         commitments: list[Commitment], max_sentences: int = 4, sign_off: str | None = None,
         company: str | None = None) -> list[str]:
    errs = []
    sign_off = _sign_off(sign_off)
    body, low = out.body.strip(), out.body.lower()
    n = count_sentences(body, sign_off)
    if not 2 <= n <= max_sentences:
        errs.append(f"has {n} sentences; needs 2–{max_sentences}")
    if "?" in body:
        errs.append("contains a question mark (no asks)")
    for b in banned_phrases(company):
        if b in low or b in out.subject.lower():
            errs.append(f"uses banned phrase '{b}'")
    if MARKDOWN.search(body):
        errs.append("uses markdown formatting; must be plain text")
    if url:
        if url not in body:
            errs.append("does not include the exact URL")
        if paywalled and "(paywalled)" not in low:
            errs.append("paywalled item is not labeled '(paywalled)'")
        others = [u for u in re.findall(r"https?://\S+", body) if u.rstrip(").,") != url]
        if others:
            errs.append("contains a URL other than the item's")
    elif re.search(r"https?://", body):
        errs.append("light-touch note must not contain links")
    if not re.search(r"^\s*" + re.escape(sign_off) + r"\.?\s*$", body.splitlines()[-1] if body else "", re.I):
        errs.append(f"must end with '{sign_off}' on its own line")
    words = len(out.subject.split())
    if not 3 <= words <= 8 or "!" in out.subject or re.match(r"(?i)(re:|fyi|quick)", out.subject.strip()):
        errs.append("subject must be 3–8 specific words, no 'Quick'/'FYI'/'Re:'/'!'")
    if not reference_is_real(contact, commitments, out.referenced_field, out.referenced_quote):
        errs.append(f"cites '{out.referenced_quote}' as from {out.referenced_field}, but that isn't in their profile")
    return errs


def _profile(contact: Contact, commitments: list[Commitment], me: str) -> str:
    cms = [f"- [{me if c.owner == 'me' else 'them'}] {c.description} (due {c.due}, {c.status})"
           for c in commitments if c.contact_id == contact.id]
    return (
        f"Name: {contact.name}\nRole: {contact.role or '-'}\nCompany: {contact.company or '-'}\n"
        f"What they sell (what_they_sell): {contact.what_they_sell or '-'}\nTheir customers (icp): {contact.icp or '-'}\n"
        f"Wants to meet (wants_to_meet): {contact.wants_to_meet or '-'}\n"
        "Topics (topics):\n" + "\n".join(f"- {t}" for t in contact.topics) + "\n"
        "Light personal (light_personal):\n" + "\n".join(f"- {p}" for p in contact.light_personal) + "\n"
        "Commitments (commitments):\n" + ("\n".join(cms) or "- none")
    )


def write_text(kind: str, contact: Contact, commitments: list[Commitment], cfg: Config,
               item: Candidate | None = None, url: str | None = None, reason: str = "") -> tuple[DraftOut | None, list[str]]:
    voice = (ROOT / "voice.md").read_text()
    owner = cfg.owner
    system = prompt("draft" if kind == "share" else "light_touch", owner) + f"\n\n# {owner.first}'s voice notes\n" + voice
    user = "CONTACT PROFILE\n" + _profile(contact, commitments, owner.first)
    if item:
        user += (f"\n\nITEM\nTitle: {item.title}\nPublisher: {item.source}\n"
                 f"Published: {item.published.date() if item.published else '?'}\nSummary: {item.snippet or '-'}\n"
                 f"URL: {url}\nPaywalled: {'yes' if item.paywalled else 'no'}\n"
                 f"Why it was picked for them: {reason}")
    max_s = 4 if kind == "share" else 3
    out = claude.extract(cfg.models.drafting, system, user, DraftOut, max_tokens=4000)
    if out.skip:
        return out, []
    errs = lint(out, url, bool(item and item.paywalled), contact, commitments, max_s,
                    owner.first, owner.company)
    if errs:  # one rewrite with the problems spelled out
        retry = user + "\n\nYOUR PREVIOUS DRAFT FAILED THESE CHECKS; fix all of them:\n- " + "\n- ".join(errs) \
            + f"\n\nPrevious draft:\nSubject: {out.subject}\n{out.body}"
        out = claude.extract(cfg.models.drafting, system, retry, DraftOut, max_tokens=4000)
        if out.skip:
            return out, []
        errs = lint(out, url, bool(item and item.paywalled), contact, commitments, max_s,
                    owner.first, owner.company)
    return out, errs


# ---------- finding the real article URL behind a Google News link ----------

def resolve_url(item: Candidate, cfg: Config, log: RunLog) -> str:
    if not item.via_google_news:
        return item.url
    domain = (urlparse(item.source_url).hostname or "").removeprefix("www.") if item.source_url else ""
    if not domain:
        log.say(f"Couldn't find the publisher's own link for '{item.title}'; using the Google News link.")
        return item.url
    import anthropic
    want = title_key(item.title)
    try:
        resp = claude.client().messages.create(
            model=cfg.models.scoring, max_tokens=1000,
            messages=[{"role": "user", "content": f'Find this article on {domain}: "{item.title}". Reply with just its URL.'}],
            tools=[{"type": "web_search_20260318", "name": "web_search", "max_uses": 2, "allowed_domains": [domain]}],
        )
    except anthropic.APIError:
        return item.url
    best, best_overlap = None, 0.0
    want_words = set(want.split())
    for b in resp.content:
        if b.type == "web_search_tool_result" and isinstance(b.content, list):
            for r in b.content:
                got = set(title_key(r.title or "").split())
                overlap = len(want_words & got) / max(1, len(want_words))
                if overlap > best_overlap:
                    best, best_overlap = r.url, overlap
    if best and best_overlap >= 0.7:
        log.say(f"Found the publisher link for '{item.title}'.")
        return best
    log.say(f"Couldn't confirm the publisher's link for '{item.title}'; using the Google News link.")
    return item.url


# ---------- creating drafts ----------

def create_drafts(picks, backstop, contacts: list[Contact], commitments: list[Commitment], store: Store,
                  gmail_factory: Callable, cfg: Config, log: RunLog, light_touch_slots: int) -> list[Drafted]:
    by_id = {c.id: c for c in contacts}
    now = datetime.now(timezone.utc)
    done: list[Drafted] = []
    gmail = None

    def gm():
        nonlocal gmail
        if gmail is None:
            gmail = gmail_factory()
        return gmail

    jobs = [("share", p.item.contact_id, p.item) for p in picks]
    jobs += [("light_touch", b.contact_id, None) for b in backstop[:light_touch_slots]]

    for kind, cid, scored in jobs:
        c = by_id[cid]
        if not c.email:
            log.say(f"No draft for {c.name}: no email on file.")
            continue
        item = scored.candidate if scored else None
        url = resolve_url(item, cfg, log) if item else None
        try:
            out, errs = write_text(kind, c, commitments, cfg, item, url, scored.reason if scored else "")
        except claude.ClaudeError as e:
            log.say(f"No draft for {c.name}: {e}")
            continue
        if out is None or out.skip:
            log.say(f"No {kind.replace('_', '-')} draft for {c.name}: {out.skip_reason if out else 'no output'}.")
            continue
        if errs:
            log.say(f"No draft for {c.name}: still failed checks after a rewrite ({'; '.join(errs)}).")
            continue

        res = store.effects.write(f"create Gmail DRAFT to {c.name} <{c.email}>: '{out.subject}'",
                                  lambda: gm().create_draft(c.email, out.subject, out.body))
        draft_id = res["id"]
        msg = res.get("message", {}) or {}
        from pif.clients.gmail import draft_link
        link = draft_link(msg["id"]) if msg.get("id") else None

        cu = canonical_url(url) if url else f"light-touch:{c.id}:{now.date()}"
        share = Share(contact_id=c.id, kind=kind, url=url or "", canonical_url=cu,
                      dedupe_key=dedupe_key(c.id, cu), title=item.title if item else out.subject,
                      source=item.source if item else None, matched_topic=scored.matched_topic if scored else None,
                      score=scored.score if scored else None, reason=scored.reason if scored else "cadence backstop",
                      paywalled=bool(item and item.paywalled), draft_id=draft_id, message_id=msg.get("id"),
                      thread_id=msg.get("threadId"), status="drafted", drafted_at=now, run_id=log.run_id,
                      subject=out.subject, draft_body=out.body)
        share_id = store.create_share(share)
        store.update_contact(c.id, {"next_eligible": date.today() + timedelta(days=cfg.selector.cooldown_days)},
                             label=c.name)
        done.append(Drafted(contact_name=c.name, contact_id=c.id, kind=kind, subject=out.subject, body=out.body,
                            title=share.title, url=url, draft_link=link, share_id=share_id))
        log.say(f"Drafted {kind.replace('_', '-')} for {c.name}: '{out.subject}'.")
    return done
