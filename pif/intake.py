"""INTAKE: transcript/notes -> contact profile -> your approval -> Airtable.

Nothing is saved until you approve. The raw transcript is never stored; only a
short label (e.g. "Boardy email") and a hash so the same source isn't imported twice.
"""

from __future__ import annotations

import hashlib
import json
from datetime import date, timedelta
from pathlib import Path

from pydantic import BaseModel, Field

from pif import safety
from pif.clients import claude
from pif.config import ROOT, Config, prompt
from pif.log import RunLog
from pif.models import (
    PROFILE_FIELDS, Commitment, Contact, IntakeExtraction, MutualFit, MutualFitResult,
)
from pif.store.base import Store

DRAFTS_DIR = ROOT / ".pif" / "drafts"

# Text fields describing their business: only flag sensitive terms said about a person.
BUSINESS_TEXT = ["role", "location", "what_they_sell", "icp", "wants_to_meet", "referral_terms"]


class IntakeDraft(BaseModel):
    contact: Contact
    commitments: list[Commitment] = Field(default_factory=list)
    strength_reason: str = ""
    mutual_fit: list[MutualFit] = Field(default_factory=list)
    sensitive_removed: list[str] = Field(default_factory=list)  # categories only, never the detail
    warnings: list[str] = Field(default_factory=list)


def source_hash(text: str) -> str:
    return hashlib.sha256(" ".join(text.split()).encode()).hexdigest()[:16]


def _date(s: str | None) -> date | None:
    if not s:
        return None
    try:
        return date.fromisoformat(s[:10])
    except ValueError:
        return None


def extract(text: str, cfg: Config, today: date, hint: str = "") -> IntakeExtraction:
    user = (
        f"Today is {today.isoformat()}.\n"
        + (f"Context from {cfg.owner.first}: {hint}\n" if hint else "")
        + "\n<source>\n" + text + "\n</source>"
    )
    return claude.extract(cfg.models.intake, prompt("intake", cfg.owner), user, IntakeExtraction)


def apply_safety(draft: IntakeDraft) -> IntakeDraft:
    """Strip sensitive details from every stored field. Safe to run repeatedly."""
    c = draft.contact
    removed = list(draft.sensitive_removed)

    def note(cats):
        removed.extend(x for x in cats if x not in removed)

    updates = {}
    for f in BUSINESS_TEXT:
        clean, cats = safety.scrub_text(getattr(c, f), personal_only=True)
        updates[f] = clean
        note(cats)
    topics, cats = safety.scrub_list(c.topics, personal_only=True)
    note(cats)
    personal, cats = safety.scrub_list(c.light_personal)  # strict: any mention is dropped
    note(cats)
    updates.update(topics=topics, light_personal=personal)

    kept = []
    for cm in draft.commitments:
        cats = safety.sensitive_categories(cm.description, personal_only=True)
        if cats:
            note(cats)
        else:
            kept.append(cm)

    return draft.model_copy(update={
        "contact": c.model_copy(update=updates),
        "commitments": kept,
        "sensitive_removed": removed,
    })


def build_draft(ex: IntakeExtraction, cfg: Config, today: date, source_label: str, text_hash: str) -> IntakeDraft:
    warnings: list[str] = []
    date_met = _date(ex.date_met) or today
    if not ex.date_met:
        warnings.append("Date met wasn't in the source; using today.")
    if not ex.email:
        warnings.append("No email address found; add one before drafts can be created for this contact.")

    topics = [t.strip() for t in ex.topics if t.strip()]
    if len(topics) < 5:
        warnings.append(f"Only {len(topics)} topics found (target 5–8); consider adding more.")
    if len(topics) > 8:
        warnings.append(f"{len(topics)} topics returned; kept the first 8.")
        topics = topics[:8]

    inferred = [f for f in ex.inferred_fields if f in PROFILE_FIELDS]
    contact = Contact(
        name=ex.name.strip(),
        email=(ex.email or "").strip() or None,
        company=ex.company, role=ex.role, location=ex.location,
        how_met=ex.how_met, date_met=date_met,
        what_they_sell=ex.what_they_sell, icp=ex.icp, wants_to_meet=ex.wants_to_meet,
        topics=topics,
        referral_terms=ex.referral_terms_discussed or cfg.referral_terms_default,
        strength=min(5, max(1, ex.strength)),
        light_personal=[p.strip() for p in ex.light_personal if p.strip()],
        inferred_fields=inferred,
        status="active",
        last_touch=date_met,
        intake_source=source_label,
        intake_source_hash=text_hash,
    )

    commitments = []
    for cm in ex.commitments:
        due = _date(cm.due)
        inferred_due = cm.due_inferred or due is None
        if due is None:
            due = date_met + timedelta(days=cfg.intake.default_commitment_due_days)
        commitments.append(Commitment(owner=cm.owner, description=cm.description.strip(),
                                      due=due, due_inferred=inferred_due))

    draft = IntakeDraft(contact=contact, commitments=commitments,
                        strength_reason=ex.strength_reason, warnings=warnings,
                        sensitive_removed=list(ex.sensitive_topics_omitted))
    return apply_safety(draft)


def suggest_mutual_fit(contact: Contact, existing: list[Contact], cfg: Config) -> list[MutualFit]:
    pool = [c for c in existing if c.id and c.status != "archived"]
    if not pool:
        return []
    lines = [
        f"- contact_id={c.id} | {c.name} | {c.role or '?'} at {c.company or '?'} | sells: {c.what_they_sell or '?'} "
        f"| ICP: {c.icp or '?'} | wants to meet: {c.wants_to_meet or '?'}"
        for c in pool
    ]
    user = (
        "NEW contact:\n"
        f"{contact.name} | {contact.role} at {contact.company} | sells: {contact.what_they_sell} | "
        f"ICP: {contact.icp} | wants to meet: {contact.wants_to_meet}\n\nEXISTING contacts:\n" + "\n".join(lines)
    )
    result = claude.extract(cfg.models.intake, prompt("mutual_fit", cfg.owner), user, MutualFitResult, max_tokens=4000)
    valid = {c.id: c for c in pool}
    # Code check: only keep suggestions that point at a real contact.
    return [s.model_copy(update={"contact_name": valid[s.contact_id].name})
            for s in result.suggestions if s.contact_id in valid][:3]


def prepare(text: str, store: Store, cfg: Config, log: RunLog, source_label: str,
            hint: str = "", today: date | None = None) -> IntakeDraft:
    today = today or date.today()
    h = source_hash(text)
    log.say(f"Reading {source_label} ({len(text.split())} words). The raw text will not be stored.")
    existing = store.list_contacts()
    if any(c.intake_source_hash == h for c in existing):
        log.say("Warning: this exact source was already imported once.")

    ex = extract(text, cfg, today, hint)
    draft = build_draft(ex, cfg, today, source_label, h)
    if draft.sensitive_removed:
        log.say("Left out sensitive details (categories only): " + ", ".join(draft.sensitive_removed) + ".")

    dup = store.find_contact(draft.contact.email, draft.contact.name, draft.contact.company)
    if dup:
        draft.warnings.append(f"Looks like an existing contact ({dup.name}, {dup.company}). Saving would create a duplicate; update them in Airtable instead.")

    draft.mutual_fit = suggest_mutual_fit(draft.contact, existing, cfg)
    log.say(f"Profile ready for {draft.contact.name}: {len(draft.contact.topics)} topics, "
            f"{len(draft.commitments)} commitments, {len(draft.mutual_fit)} mutual-fit suggestions.")
    return draft


def save(draft: IntakeDraft, store: Store, log: RunLog, allow_duplicate: bool = False) -> str:
    """Persist an APPROVED draft. Re-validates and re-scrubs, since the draft may have been edited."""
    draft = apply_safety(IntakeDraft.model_validate(draft.model_dump()))
    c = draft.contact
    if not allow_duplicate and store.find_contact(c.email, c.name, c.company):
        raise ValueError(f"{c.name} already exists in Airtable. Not saving a duplicate.")
    contact_id = store.create_contact(c)
    for cm in draft.commitments:
        store.create_commitment(cm.model_copy(update={"contact_id": contact_id}))
    store.create_run({
        "run_id": log.run_id, "kind": "intake", "dry_run": log.dry_run,
        "counts": json.dumps({"contacts": 1, "commitments": len(draft.commitments)}),
        "summary": f"Intake saved {c.name} ({c.company}) with {len(draft.commitments)} commitments.",
    })
    if log.dry_run:
        log.say(f"Dry run: would have saved {c.name} with {len(draft.commitments)} commitments. Nothing was written.")
    else:
        log.say(f"Saved {c.name} with {len(draft.commitments)} commitments.")
    return contact_id


def write_draft_file(draft: IntakeDraft, path: Path | None = None) -> Path:
    DRAFTS_DIR.mkdir(parents=True, exist_ok=True)
    slug = "".join(ch if ch.isalnum() else "-" for ch in draft.contact.name.lower()).strip("-")
    p = path or DRAFTS_DIR / f"{date.today().isoformat()}-{slug}.json"
    p.write_text(draft.model_dump_json(indent=2))
    return p


def read_draft_file(path: Path) -> IntakeDraft:
    return IntakeDraft.model_validate_json(path.read_text())
