"""Phase 1: intake, sensitive-data rule, dry-run guarantee, LinkedIn block, repo hygiene."""

import io
import json
from datetime import date
from pathlib import Path

import pytest

from pif import intake, safety
from pif.config import Config
from pif.effects import Effects
from pif.log import RunLog
from pif.models import Contact, IntakeCommitment, IntakeExtraction, MutualFit, MutualFitResult
from pif.store.memory_store import MemoryStore

ROOT = Path(__file__).resolve().parent.parent
TODAY = date(2026, 12, 11)


def _log(dry):
    return RunLog("test", dry, to_file=False, stream=io.StringIO())


def _extraction(**over):
    base = dict(
        name="Dana Reyes", email="dana@acme.io", company="Acme", role="VP Marketing",
        location="Austin, TX", how_met="Boardy", date_met="2026-12-09",
        what_they_sell="Debt collection software for fintech lenders",
        icp="Series B+ fintech lenders in North America",
        wants_to_meet="CMOs at Series C fintechs; analysts covering collections tech",
        topics=["collections automation", "fintech compliance", "CFPB rules", "AI in lending",
                "Series B marketing", "analyst relations for fintech"],
        commitments=[
            IntakeCommitment(owner="me", description="Send Dana the Gartner AR primer", due="2026-12-16", due_inferred=True),
            IntakeCommitment(owner="them", description="Intro Alex to their CEO", due=None, due_inferred=True),
        ],
        referral_terms_discussed=None, strength=2, strength_reason="First call, friendly",
        light_personal=["Grew up in El Paso", "Went to SaaStr Annual", "Her mom is in chemo"],
        inferred_fields=["location", "not_a_field"],
        sensitive_topics_omitted=[],
    )
    base.update(over)
    return IntakeExtraction(**base)


# ---------------- sensitive-data rule ----------------

def test_light_personal_drops_sensitive_items():
    d = intake.build_draft(_extraction(), Config(), TODAY, "Boardy email", "h")
    assert d.contact.light_personal == ["Grew up in El Paso", "Went to SaaStr Annual"]
    assert "health" in d.sensitive_removed


def test_business_words_are_not_false_positives():
    # "Debt" describes their product, not a person: keep it.
    d = intake.build_draft(_extraction(), Config(), TODAY, "Boardy email", "h")
    assert "Debt collection" in d.contact.what_they_sell


def test_personal_sensitive_detail_in_business_field_is_removed():
    ex = _extraction(icp="Fintech lenders. She mentioned her divorce is slowing her down.")
    d = intake.build_draft(ex, Config(), TODAY, "x", "h")
    assert d.contact.icp == "Fintech lenders."
    assert "family hardship" in d.sensitive_removed


@pytest.mark.parametrize("text,cat", [
    ("He is going through chemo", "health"),
    ("Their father passed away last month", "family hardship"),
    ("She was laid off in June", "finances"),
    ("He's a big Republican donor", "politics"),
    ("They go to church every Sunday", "religion"),
])
def test_categories(text, cat):
    assert cat in safety.sensitive_categories(text)


def test_save_rescrubs_edited_draft():
    """Even if someone hand-edits a draft file to add a sensitive detail, save strips it."""
    d = intake.build_draft(_extraction(), Config(), TODAY, "x", "h")
    d.contact.light_personal.append("He's in recovery from addiction")
    store = MemoryStore(Effects(False, _log(False)))
    intake.save(d, store, _log(False))
    assert store.contacts[0].light_personal == ["Grew up in El Paso", "Went to SaaStr Annual"]


# ---------------- intake shaping ----------------

def test_build_draft_defaults_and_flags():
    ex = _extraction(topics=[f"t{i}" for i in range(10)])
    d = intake.build_draft(ex, Config(referral_terms_default="10%, negotiable"), TODAY, "Boardy email", "h")
    c = d.contact
    assert len(c.topics) == 8 and any("kept the first 8" in w for w in d.warnings)
    assert c.inferred_fields == ["location"]  # unknown field names dropped
    assert c.referral_terms.startswith("10%")
    assert c.last_touch == date(2026, 12, 9)
    them = d.commitments[1]
    assert them.due == date(2026, 12, 16) and them.due_inferred  # date_met + 7, flagged


def test_missing_email_warns():
    d = intake.build_draft(_extraction(email=None), Config(), TODAY, "x", "h")
    assert any("No email" in w for w in d.warnings)


def test_mutual_fit_keeps_only_real_contacts(monkeypatch):
    existing = [Contact(id="recA", name="Sam Lee", company="LedgerCo", what_they_sell="AR analytics")]

    def fake_extract(model, system, user, schema, max_tokens=16000):
        return MutualFitResult(suggestions=[
            MutualFit(contact_id="recA", contact_name="?", reason="Same ICP"),
            MutualFit(contact_id="recMADEUP", contact_name="Ghost", reason="n/a"),
        ])

    monkeypatch.setattr(intake.claude, "extract", fake_extract)
    out = intake.suggest_mutual_fit(Contact(name="Dana"), existing, Config())
    assert [m.contact_id for m in out] == ["recA"] and out[0].contact_name == "Sam Lee"


def test_prepare_end_to_end_offline(monkeypatch):
    calls = []

    def fake_extract(model, system, user, schema, max_tokens=16000):
        calls.append(schema.__name__)
        return _extraction() if schema is IntakeExtraction else MutualFitResult(suggestions=[])

    monkeypatch.setattr(intake.claude, "extract", fake_extract)
    store = MemoryStore(Effects(True, _log(True)))
    d = intake.prepare("transcript text", store, Config(), _log(True), "notes", today=TODAY)
    assert d.contact.name == "Dana Reyes"
    assert calls == ["IntakeExtraction"]  # no mutual-fit call when the database is empty
    assert store.write_calls == 0


# ---------------- dry-run guarantee ----------------

def test_dry_run_writes_nothing():
    log = _log(True)
    fx = Effects(True, log)
    store = MemoryStore(fx)
    d = intake.build_draft(_extraction(), Config(), TODAY, "x", "h")
    intake.save(d, store, log)
    assert store.write_calls == 0 and store.contacts == [] and fx.performed == []
    assert len(fx.planned) == 1 + 2 + 1  # contact + 2 commitments + run record


def test_live_save_writes_and_links_commitments():
    log = _log(False)
    store = MemoryStore(Effects(False, log))
    d = intake.build_draft(_extraction(), Config(), TODAY, "x", "h")
    cid = intake.save(d, store, log)
    assert store.write_calls == 4
    assert all(c.contact_id == cid for c in store.commitments)


def test_duplicate_is_refused():
    log = _log(False)
    store = MemoryStore(Effects(False, log), contacts=[Contact(id="r1", name="Dana Reyes", email="DANA@acme.io")])
    d = intake.build_draft(_extraction(), Config(), TODAY, "x", "h")
    with pytest.raises(ValueError):
        intake.save(d, store, log)


def test_raw_transcript_is_not_stored():
    log = _log(False)
    store = MemoryStore(Effects(False, log))
    secret = "UNIQUE-TRANSCRIPT-MARKER said many things"
    d = intake.build_draft(_extraction(), Config(), TODAY, "Otter call", intake.source_hash(secret))
    intake.save(d, store, log)
    dumped = json.dumps([c.model_dump(mode="json") for c in store.contacts])
    assert "UNIQUE-TRANSCRIPT-MARKER" not in dumped


# ---------------- LinkedIn block ----------------

@pytest.mark.parametrize("url", ["https://www.linkedin.com/in/someone", "https://linkedin.com/posts/x", "https://lnkd.in/abc"])
def test_linkedin_blocked(url):
    assert safety.is_blocked_url(url)
    with pytest.raises(safety.BlockedHostError):
        safety.assert_allowed_url(url)


def test_lookalike_not_blocked():
    assert not safety.is_blocked_url("https://notlinkedin.com/article")


# ---------------- repo hygiene / never-send config ----------------

def test_env_is_gitignored():
    assert ".env" in (ROOT / ".gitignore").read_text().splitlines()
    assert (ROOT / ".env.example").exists()


def test_claude_settings_deny_linkedin():
    # Connector send tools have per-user IDs; GETTING-STARTED.md shows how to add yours.
    deny = json.loads((ROOT / ".claude/settings.json").read_text())["permissions"]["deny"]
    assert "WebFetch(domain:linkedin.com)" in deny and "WebFetch(domain:www.linkedin.com)" in deny


def test_no_send_capable_code():
    """No module may import SMTP or call a Gmail/Slack send. (Phase 3 adds the Gmail proxy test.)"""
    banned = ["smtplib", ".send(", "drafts().send", "messages().send", "chat_postMessage"]
    for py in (ROOT / "pif").rglob("*.py"):
        src = py.read_text()
        for b in banned:
            assert b not in src, f"{b} found in {py}"


def test_base_id_accepts_pasted_url(monkeypatch):
    from pif.config import env
    monkeypatch.setenv("AIRTABLE_BASE_ID", "https://airtable.com/appAbCdEfGhIjKlMn/tblAbCdEfGhIjKlMn/viwm0?blocks=hide")
    assert env("AIRTABLE_BASE_ID") == "appAbCdEfGhIjKlMn"
