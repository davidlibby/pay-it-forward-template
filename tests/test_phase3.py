"""Phase 3: the never-send guarantee, draft lint, drafting flow, digest, and a dry-run of the weekly pipeline."""

import base64
import email
import inspect
import io
from datetime import date, datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest

from pif import digest, drafter, pipeline
from pif.clients import gmail as gm
from pif.clients.todoist import Todoist
from pif.config import Config, OwnerCfg
from pif.drafter import DraftOut
from pif.effects import Effects
from pif.log import RunLog
from pif.models import Candidate, Commitment, Contact, Scored
from pif.monitor.run import MonitorResult
from pif.selector import Backstop, Overdue, Pick, Selection
from pif.store.memory_store import MemoryStore

NOW = datetime(2026, 12, 11, 12, tzinfo=timezone.utc)
URL = "https://news.example.com/denver-100-2026"
# Fixed test owner, so the tests don't depend on whoever is set in config.yaml.
CFG = Config(owner=OwnerCfg(name="Alex Morgan", company="Acme Studio"))
ME = dict(sign_off="Alex", company="Acme Studio")


def _log(dry=False):
    return RunLog("test", dry, to_file=False, stream=io.StringIO())


def jordan(**kw):
    base = dict(id="recS", name="Jordan Ellis", email="jordan@example.com", strength=2,
                topics=["PE-backed tech companies", "Denver private equity and venture events", "podcast guest booking"],
                wants_to_meet="Denver-area PE and VC firms that fund Series B+ companies",
                light_personal=["Based in Denver"], last_touch=date(2026, 12, 11))
    base.update(kw)
    return Contact(**base)


def item(paywalled=False, gn=False):
    return Candidate(url=URL, canonical_url=URL, title="Island tops 2026 Denver 100 ranking", source="Denver Business News",
                     source_type="google_news", published=NOW - timedelta(days=10), paywalled=paywalled,
                     via_google_news=gn)


GOOD_BODY = (f"Hi Jordan,\n\nYou mentioned wanting to meet the Denver PE and VC firms behind Series B+ companies. "
             f"This year's Denver 100 list is a ready-made map of who's growing fastest and who funded them.\n\n"
             f"{URL}\n\nAlex")


def good(**kw):
    base = dict(subject="Denver 100 fastest-growing list", body=GOOD_BODY, referenced_field="wants_to_meet",
                referenced_quote="Denver-area PE and VC firms")
    base.update(kw)
    return DraftOut(**base)


# ================= NEVER SEND =================

SEND_PATHS = [
    ("messages", "send"), ("drafts", "send"), ("messages", "insert"), ("messages", "import_"),
    ("drafts", "update"), ("drafts", "delete"), ("messages", "delete"), ("messages", "trash"),
    ("messages", "modify"), ("messages", "batchModify"), ("threads", "modify"),
]


@pytest.mark.parametrize("resource,method", SEND_PATHS)
def test_guard_blocks_send_and_mutations(resource, method):
    svc = MagicMock()
    guard = gm._Guard(svc)
    with pytest.raises(gm.NeverSendError):
        getattr(getattr(guard.users(), resource)(), method)
    # and nothing reached the real client at that level
    getattr(getattr(svc.users.return_value, resource).return_value, method).assert_not_called()


@pytest.mark.parametrize("name", ["settings", "watch", "stop", "labels", "history"])
def test_guard_blocks_other_user_resources(name):
    with pytest.raises(gm.NeverSendError):
        getattr(gm._Guard(MagicMock()).users(), name)


def test_guard_allows_draft_create_and_reads():
    svc = MagicMock()
    g = gm._Guard(svc)
    g.users().drafts().create(userId="me", body={}).execute()
    g.users().messages().list(userId="me", q="x").execute()
    g.users().threads().get(userId="me", id="t").execute()
    svc.users.return_value.drafts.return_value.create.assert_called_once()


def test_allowlist_contains_no_send():
    assert not any("send" in part.lower() for path in gm.ALLOWED for part in path)
    assert not any("send" in name.lower() for name, _ in inspect.getmembers(gm.Gmail))


def test_gmail_create_draft_is_plain_text_draft():
    svc = MagicMock()
    g = gm.Gmail(service=svc)
    g.create_draft("a@b.com", "Subject here", "Hi,\n\nBody.\n\nAlex")
    kwargs = svc.users.return_value.drafts.return_value.create.call_args.kwargs
    raw = base64.urlsafe_b64decode(kwargs["body"]["message"]["raw"])
    msg = email.message_from_bytes(raw)
    assert msg["To"] == "a@b.com" and msg.get_content_type() == "text/plain"


def test_todoist_client_cannot_complete_delete_or_edit():
    public = [n for n, _ in inspect.getmembers(Todoist, inspect.isfunction) if not n.startswith("_")]
    assert set(public) <= {"find_project", "create_project", "create_task", "task_url"}


# ================= LINT =================

def test_good_draft_passes():
    assert drafter.lint(good(), URL, False, jordan(), [], **ME) == []


@pytest.mark.parametrize("change,expect", [
    (dict(body=GOOD_BODY.replace("funded them.", "funded them. Want an intro?")), "question mark"),
    (dict(body=GOOD_BODY.replace("You mentioned", "Hope you're well. You mentioned")), "banned phrase"),
    (dict(body=GOOD_BODY.replace(URL, "")), "exact URL"),
    (dict(body=GOOD_BODY.replace("You mentioned", "**You** mentioned")), "markdown"),
    (dict(body=GOOD_BODY.replace("funded them.", "funded them. A. B. C.")), "sentences"),
    (dict(body=GOOD_BODY.replace("\n\nAlex", "")), "end with 'Alex'"),
    (dict(referenced_quote="loves golf in Scottsdale"), "isn't in their profile"),
    (dict(subject="Quick FYI!"), "subject"),
    (dict(body=GOOD_BODY.replace(URL, URL + "\nhttps://acmestudio.example")), "other than"),
])
def test_lint_catches(change, expect):
    errs = drafter.lint(good(**change), URL, False, jordan(), [], **ME)
    assert any(expect in e for e in errs), errs


def test_paywalled_needs_label():
    assert any("paywalled" in e for e in drafter.lint(good(), URL, True, jordan(), [], **ME))
    ok = good(body=GOOD_BODY.replace(URL, URL + " (paywalled)"))
    assert drafter.lint(ok, URL, True, jordan(), [], **ME) == []


def test_light_touch_must_not_have_links():
    errs = drafter.lint(good(), None, False, jordan(), [], **ME, max_sentences=3)
    assert any("must not contain links" in e for e in errs)


def test_reference_can_come_from_commitments():
    cms = [Commitment(contact_id="recS", owner="me", description="Introduce Jordan to a client needing media training")]
    assert drafter.reference_is_real(jordan(), cms, "commitments", "introduce Jordan to a client")


def test_sentence_count_ignores_greeting_url_and_signoff():
    assert drafter.count_sentences(GOOD_BODY, "Alex") == 2


# ================= DRAFTING FLOW =================

def _pick():
    c = jordan()
    s = Scored(contact_id=c.id, contact_name=c.name, candidate=item(), score=5, reason="Denver PE/VC map",
               matched_topic="PE-backed tech companies")
    return Pick(item=s, tier=3, tier_name="other")


def test_live_draft_creates_gmail_draft_and_logs_share(monkeypatch):
    monkeypatch.setattr(drafter.claude, "extract", lambda *a, **k: good())
    log = _log()
    store = MemoryStore(Effects(False, log), contacts=[jordan()])
    fake_gmail = MagicMock()
    fake_gmail.create_draft.return_value = {"id": "r-1", "message": {"id": "m-1", "threadId": "t-1"}}
    done = drafter.create_drafts([_pick()], [], store.contacts, [], store, lambda: fake_gmail, CFG, log, 4)
    assert len(done) == 1 and done[0].draft_link.endswith("compose=m-1")
    fake_gmail.create_draft.assert_called_once()
    sh = store.shares[0]
    assert (sh.status, sh.draft_id, sh.thread_id, sh.canonical_url) == ("drafted", "r-1", "t-1", URL)
    assert store.contacts[0].next_eligible == date.today() + timedelta(days=21)


def test_dry_run_never_touches_gmail(monkeypatch):
    monkeypatch.setattr(drafter.claude, "extract", lambda *a, **k: good())
    log = _log(True)
    store = MemoryStore(Effects(True, log), contacts=[jordan()])
    factory = MagicMock()
    done = drafter.create_drafts([_pick()], [], store.contacts, [], store, factory, CFG, log, 4)
    assert len(done) == 1  # text was written so you can read it
    factory.assert_not_called()
    assert store.write_calls == 0


def test_draft_failing_lint_twice_is_skipped(monkeypatch):
    bad = good(body=GOOD_BODY.replace("funded them.", "funded them. Let me know?"))
    calls = []
    monkeypatch.setattr(drafter.claude, "extract", lambda *a, **k: calls.append(1) or bad)
    log = _log()
    store = MemoryStore(Effects(False, log), contacts=[jordan()])
    factory = MagicMock()
    assert drafter.create_drafts([_pick()], [], store.contacts, [], store, factory, CFG, log, 4) == []
    assert len(calls) == 2  # original + one rewrite
    factory.assert_not_called()
    assert store.shares == []


def test_model_can_decline(monkeypatch):
    monkeypatch.setattr(drafter.claude, "extract", lambda *a, **k: good(skip=True, skip_reason="weak hook"))
    log = _log()
    store = MemoryStore(Effects(False, log), contacts=[jordan()])
    factory = MagicMock()
    assert drafter.create_drafts([], [Backstop(contact_name="S", contact_id="recS", days_untouched=50, strength=3)],
                                 store.contacts, [], store, factory, CFG, log, 1) == []
    factory.assert_not_called()


def test_light_touch_only_within_free_slots(monkeypatch):
    monkeypatch.setattr(drafter.claude, "extract", lambda *a, **k: good())
    log = _log(True)
    store = MemoryStore(Effects(True, log), contacts=[jordan()])
    bs = [Backstop(contact_name="S", contact_id="recS", days_untouched=50, strength=3)]
    assert drafter.create_drafts([], bs, store.contacts, [], store, MagicMock(), CFG, log, 0) == []


# ================= DIGEST =================

def test_digest_content():
    d = drafter.Drafted(contact_name="Jordan", contact_id="recS", kind="share", subject="s", body="b",
                        title="Denver 100", url=URL, draft_link="https://mail.google.com/x")
    sel = Selection(overdue=[Overdue(contact_name="Jordan", owner="me", description="send deck", due=date(2026, 12, 1))],
                    backstop=[Backstop(contact_name="Old Friend", contact_id="recO", days_untouched=60, strength=4)])
    title, desc = digest.render([d], sel, [], [], date(2026, 12, 11))
    assert title == "Review pay-it-forward drafts (1)"
    assert "https://mail.google.com/x" in desc and "send deck" in desc and "Old Friend" in desc


def test_no_task_when_nothing_to_review():
    assert not digest.needs_task([], Selection(), [])


def test_digest_post_dry_run_never_calls_todoist():
    factory = MagicMock()
    log = _log(True)
    assert digest.post("t", "d", Effects(True, log), factory, log) is None
    factory.assert_not_called()


# ================= WEEKLY PIPELINE (dry-run, end to end) =================

def test_weekly_dry_run_writes_nothing_anywhere(monkeypatch, tmp_path):
    c = jordan()
    pick_item = _pick().item
    monkeypatch.setattr(pipeline, "run_monitor", lambda *a, **k: MonitorResult(kept=[pick_item]))
    monkeypatch.setattr(drafter.claude, "extract", lambda *a, **k: good())
    monkeypatch.setattr(pipeline, "ROOT", tmp_path)
    log = _log(True)
    store = MemoryStore(Effects(True, log), contacts=[c])
    fake_gmail = MagicMock()
    fake_gmail.search.return_value = []  # feedback reads Gmail even in dry-run; reads are fine
    gmail_f, todo_f = MagicMock(return_value=fake_gmail), MagicMock()
    report = pipeline.weekly(store, CFG, log, gmail_factory=gmail_f, todoist_factory=todo_f)
    fake_gmail.create_draft.assert_not_called()
    todo_f.assert_not_called()
    assert store.write_calls == 0 and store.shares == []
    assert "Review pay-it-forward drafts (1)" in report and "Denver 100" in report


# ================= IMPROVEMENTS: near misses, network retry =================

def test_near_misses_shown_in_report_but_never_drafted():
    from pif.monitor.report import render
    nm = _pick().item.model_copy(update={"score": 3})
    mr = MonitorResult(near_misses=[nm], stats={"Jordan": {"found": 1, "too_old_or_undated": 0, "duplicates": 0,
                                                              "already_shared": 0, "scored": 1, "kept": 0}})
    from pif.selector import select
    sel = select([jordan()], mr.kept, [], [], date(2026, 12, 11), CFG)
    assert sel.picks == []
    assert "Near misses" in render(mr, sel, date(2026, 12, 11), True) and "Denver 100" in render(mr, sel, date(2026, 12, 11), True)


def test_claude_retries_once_after_network_failure(monkeypatch):
    from pif.clients import claude
    monkeypatch.setattr(claude, "RETRY_WAIT_SECONDS", 0)
    calls = []

    def flaky(*a, **k):
        calls.append(1)
        if len(calls) == 1:
            raise claude._NetworkError("down")
        return "ok"
    monkeypatch.setattr(claude, "_extract", flaky)
    assert claude.extract("m", "s", "u", DraftOut) == "ok" and len(calls) == 2


def test_claude_gives_up_after_second_network_failure(monkeypatch):
    from pif.clients import claude
    monkeypatch.setattr(claude, "RETRY_WAIT_SECONDS", 0)
    calls = []
    monkeypatch.setattr(claude, "_extract", lambda *a, **k: calls.append(1) or (_ for _ in ()).throw(claude._NetworkError("down")))
    with pytest.raises(claude.ClaudeError, match="even after a retry"):
        claude.extract("m", "s", "u", DraftOut)
    assert len(calls) == 2


def test_non_network_errors_are_not_retried(monkeypatch):
    from pif.clients import claude
    calls = []
    monkeypatch.setattr(claude, "_extract", lambda *a, **k: calls.append(1) or (_ for _ in ()).throw(claude.ClaudeError("refused")))
    with pytest.raises(claude.ClaudeError, match="refused"):
        claude.extract("m", "s", "u", DraftOut)
    assert len(calls) == 1
