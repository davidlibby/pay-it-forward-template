"""Phase 4: feedback classification, replies, last_touch, voice learning, monthly report, workflows."""

import base64
import inspect
import io
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
import yaml

from pif import feedback as fb
from pif import monthly, voice
from pif.config import Config
from pif.effects import Effects
from pif.feedback import Edit
from pif.log import RunLog
from pif.models import Contact, Share
from pif.store.memory_store import MemoryStore

ROOT = Path(__file__).resolve().parent.parent
NOW = datetime(2026, 12, 28, 12, tzinfo=timezone.utc)
URL = "https://example.com/story"
DRAFT = f"Hi Jordan,\n\nYou mentioned podcast spots. This roundup lists shows looking for founders.\n\n{URL}\n\nAlex"
ME = "me@example.org"


def _log(dry=False):
    return RunLog("test", dry, to_file=False, stream=io.StringIO())


def contact(**kw):
    base = dict(id="recS", name="Jordan Ellis", email="jordan@example.com", last_touch=date(2026, 12, 1))
    base.update(kw)
    return Contact(**base)


def share(days_ago=3, **kw):
    base = dict(id="sh1", contact_id="recS", url=URL, canonical_url=URL, dedupe_key="k", title="Podcast roundup",
                draft_id="d1", message_id="m0", thread_id="t1", status="drafted",
                drafted_at=NOW - timedelta(days=days_ago), draft_body=DRAFT, source="Substack",
                matched_topic="podcast guest booking")
    base.update(kw)
    return Share(**base)


def msg(id, body, thread="t1", sent_at=None, sender=ME, labels=("SENT",)):
    data = base64.urlsafe_b64encode(body.encode()).decode()
    ts = int((sent_at or NOW - timedelta(days=1)).timestamp() * 1000)
    return {"id": id, "threadId": thread, "labelIds": list(labels), "internalDate": str(ts),
            "payload": {"mimeType": "multipart/alternative", "headers": [{"name": "From", "value": sender}],
                        "parts": [{"mimeType": "text/plain", "body": {"data": data}}]}}


class FakeGmail:
    """Read-only fake. Has no send/delete/modify methods at all, like the real wrapper's read side."""

    def __init__(self, drafts=(), sent=(), threads=None, inbox=()):
        self.drafts, self.sent, self.threads, self.inbox = set(drafts), list(sent), threads or {}, list(inbox)

    def get_draft(self, did):
        return {"id": did} if did in self.drafts else None

    def search(self, q, max_results=20):
        pool = self.inbox if q.startswith("from:") else self.sent
        return [{"id": m["id"]} for m in pool][:max_results]

    def get_message(self, mid):
        return next(m for m in self.sent + self.inbox if m["id"] == mid)

    def get_thread(self, tid):
        return self.threads.get(tid, {"messages": []})


def run(store_shares, gmail, contacts=None, dry=False):
    log = _log(dry)
    store = MemoryStore(Effects(dry, log), contacts=contacts or [contact()], shares=store_shares)
    res = fb.run_feedback(store, lambda: gmail, log, now=NOW)
    return store, res


# ---------- classification ----------

def test_draft_still_there_is_left_alone_before_14_days():
    store, _ = run([share(days_ago=3)], FakeGmail(drafts={"d1"}))
    assert store.shares[0].status == "drafted"


def test_unsent_draft_after_14_days_is_skipped_but_left_in_gmail():
    g = FakeGmail(drafts={"d1"})
    store, _ = run([share(days_ago=15)], g)
    assert store.shares[0].status == "skipped" and "d1" in g.drafts


def test_sent_unchanged_is_sent():
    store, _ = run([share()], FakeGmail(sent=[msg("m1", DRAFT)]))
    s = store.shares[0]
    assert s.status == "sent" and s.edit_similarity >= 0.85 and s.sent_at is not None


def test_signature_and_quoted_text_dont_count_as_edits():
    body = DRAFT + "\n--\nAlex | Acme Studio\n\nOn Mon, someone wrote:\n> earlier"
    store, _ = run([share()], FakeGmail(sent=[msg("m1", body)]))
    assert store.shares[0].status == "sent"


def test_sent_with_edits_is_edited_and_feeds_voice_learning():
    edited = f"Jordan, saw this and thought of your podcast push. Worth a skim.\n\n{URL}\n\nD"
    store, res = run([share()], FakeGmail(sent=[msg("m1", edited)]))
    assert store.shares[0].status == "edited" and store.shares[0].edit_similarity < 0.85
    assert len(res.edits) == 1 and res.edits[0].sent.startswith("Jordan, saw this")


def test_matched_by_url_when_thread_differs():
    store, _ = run([share()], FakeGmail(sent=[msg("m1", DRAFT, thread="other")]))
    assert store.shares[0].status == "sent" and store.shares[0].thread_id == "other"


def test_unrelated_sent_mail_is_not_a_match():
    g = FakeGmail(sent=[msg("m1", "Lunch Thursday works.", thread="zzz")])
    store, _ = run([share(days_ago=3)], g)
    assert store.shares[0].status == "drafted"          # too early to call it deleted
    store, _ = run([share(days_ago=15)], g)
    assert store.shares[0].status == "deleted"


def test_reply_detected_in_thread():
    sent = share(status="sent", sent_at=NOW - timedelta(days=2))
    reply = msg("r1", "Thanks!", sender="Jordan <jordan@example.com>", sent_at=NOW - timedelta(days=1), labels=())
    store, res = run([sent], FakeGmail(threads={"t1": {"messages": [reply]}}))
    assert store.shares[0].reply_received and res.changes["replies"] == 1


def test_no_reply_check_after_30_days():
    old = share(status="sent", sent_at=NOW - timedelta(days=31))
    reply = msg("r1", "Thanks!", sender="jordan@example.com", sent_at=NOW, labels=())
    store, _ = run([old], FakeGmail(threads={"t1": {"messages": [reply]}}, inbox=[reply]))
    assert not store.shares[0].reply_received


def test_last_touch_moves_forward_only():
    g = FakeGmail(sent=[msg("m9", "hi", sent_at=datetime(2026, 12, 20, tzinfo=timezone.utc))])
    store, _ = run([], g)
    assert store.contacts[0].last_touch == date(2026, 12, 20)
    store, _ = run([], g, contacts=[contact(last_touch=date(2026, 12, 25))])
    assert store.contacts[0].last_touch == date(2026, 12, 25)


def test_feedback_dry_run_writes_nothing():
    store, res = run([share()], FakeGmail(sent=[msg("m1", DRAFT)]), dry=True)
    assert store.shares[0].status == "drafted" and store.write_calls == 0 and res.changes["sent"] == 1


def test_feedback_only_reads_gmail():
    src = inspect.getsource(fb)
    for banned in ("create_draft", ".send", "delete(", "trash", "modify", "update_draft"):
        assert banned not in src


# ---------- voice learning ----------

def test_voice_notes_drop_names_urls_and_sensitive():
    notes = ["Opens with the takeaway, not 'You mentioned'", "Mentions Jordan by first name only",
             "Adds https://x.com links", "Asks how their medical leave went", "Signs off with just D"]
    assert voice.clean(notes, ["Jordan Ellis"]) == ["Opens with the takeaway, not 'You mentioned'",
                                                     "Signs off with just D"]


def test_voice_learn_appends_only_when_live(monkeypatch, tmp_path):
    p = tmp_path / "voice.md"
    p.write_text("# voice\n\n## Learned from edits\n")
    monkeypatch.setattr(voice.claude, "extract", lambda *a, **k: voice.VoiceNotes(notes=["Shorter openers"]))
    e = [Edit("Jordan Ellis", "a", "b", 0.5)]
    voice.learn(e, Config(), Effects(True, _log(True)), _log(True), path=p)
    assert "Shorter openers" not in p.read_text()
    voice.learn(e, Config(), Effects(False, _log()), _log(), path=p)
    assert p.read_text().rstrip().endswith("Shorter openers")


def test_voice_learn_skips_without_edits(monkeypatch):
    monkeypatch.setattr(voice.claude, "extract", lambda *a, **k: pytest.fail("should not call Claude"))
    assert voice.learn([], Config(), Effects(False, _log()), _log()) == []


# ---------- monthly report ----------

def test_monthly_rates_and_suggestions():
    rows = [share(id=f"s{i}", status=st, reply_received=(i == 0), edit_similarity=0.6 if st == "edited" else None,
                  source=src)
            for i, (st, src) in enumerate([("sent", "Good"), ("edited", "Good"), ("sent", "Good"),
                                           ("deleted", "Bad"), ("skipped", "Bad"), ("deleted", "Bad"),
                                           ("drafted", "Good")])]
    title, body = monthly.render(rows, [contact()], NOW.date())
    assert title == "Pay-it-forward monthly report (December 2026)"
    assert "7 drafted · 3 sent (1 with edits) · 1 replies · 1 still waiting" in body
    assert "Source 'Bad': 3 drafts, none sent" in body and "Source 'Good': you sent 3 of 3" in body


def test_monthly_empty():
    assert "No drafts" in monthly.render([], [], NOW.date())[1]


# ---------- workflows ----------

def _wf(name):
    return yaml.safe_load((ROOT / ".github" / "workflows" / name).read_text())


def test_weekly_workflow_schedule_and_secrets_from_github():
    wf = _wf("weekly.yml")
    on = wf[True] if True in wf else wf["on"]  # YAML reads a bare `on:` key as True
    assert on["schedule"][0]["cron"] == "0 11 * * 1"
    assert on["workflow_dispatch"]["inputs"]["dry_run"]["default"] is True  # manual runs are dry by default
    assert all(v.startswith("${{ secrets.") for v in wf["jobs"]["weekly"]["env"].values())


def test_workflows_only_commit_voice_and_reports():
    text = (ROOT / ".github/workflows/weekly.yml").read_text() + (ROOT / ".github/workflows/monthly.yml").read_text()
    adds = [l.strip() for l in text.splitlines() if "git add" in l]
    assert adds == ["git add voice.md", "git add reports/"]
