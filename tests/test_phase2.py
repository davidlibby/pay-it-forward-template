"""Phase 2: dedupe/canonical URLs, filters, selector (cooldown, cap, priority, pause), monitor flow."""

import base64
import io
from datetime import date, datetime, timedelta, timezone

import pytest

from pif.config import Config
from pif.log import RunLog
from pif.models import (
    Candidate, Commitment, Contact, IntroMatch, ItemScore, ScoreResult, Scored, Share,
)
from pif.monitor import canonical as canon
from pif.monitor import run as mon
from pif.monitor import sources as src
from pif.selector import select

TODAY = date(2026, 12, 11)
NOW = datetime(2026, 12, 11, 12, tzinfo=timezone.utc)


def _log():
    return RunLog("test", True, to_file=False, stream=io.StringIO())


def cand(url, title="A story", days_ago=2, gn=False, source="Pub"):
    return Candidate(url=url, canonical_url=canon.canonical_url(url), title=title, source=source,
                     source_type="google_news", published=NOW - timedelta(days=days_ago), via_google_news=gn)


def contact(i, strength=2, status="active", email=True, last_touch_days=10, **kw):
    return Contact(id=f"rec{i}", name=f"Person {i}", email=f"p{i}@x.com" if email else None,
                   strength=strength, status=status, last_touch=TODAY - timedelta(days=last_touch_days),
                   topics=["topic"], **kw)


def scored(c, url="https://pub.com/a", score=4, days_ago=2):
    return Scored(contact_id=c.id, contact_name=c.name, candidate=cand(url, days_ago=days_ago),
                  score=score, reason="r")


def share(c, days_ago, status="drafted", url="https://old.com/x"):
    cu = canon.canonical_url(url)
    return Share(contact_id=c.id, url=url, canonical_url=cu, dedupe_key=canon.dedupe_key(c.id, cu),
                 title="old", status=status, drafted_at=NOW - timedelta(days=days_ago))


# ---------------- canonical URLs / dedupe ----------------

@pytest.mark.parametrize("variant", [
    "https://www.example.com/news/story/",
    "http://example.com/news/story",
    "https://example.com/news/story?utm_source=x&utm_medium=email",
    "https://example.com/news/story?fbclid=abc#comments",
    "https://example.com//news/story/amp",
    "https://amp.example.com/news/story",
])
def test_canonical_variants_collapse(variant):
    assert canon.canonical_url(variant) == "https://example.com/news/story"


def test_meaningful_params_kept_and_sorted():
    assert canon.canonical_url("https://e.com/p?b=2&a=1&utm_x=1") == "https://e.com/p?a=1&b=2"


def test_decode_old_google_news_id():
    raw = b"\x08\x13\x22\x1dhttps://example.com/article-x\xd2\x01\x00"
    token = base64.urlsafe_b64encode(raw).decode().rstrip("=")
    assert canon.decode_google_news(f"https://news.google.com/rss/articles/{token}?oc=5") == "https://example.com/article-x"


def test_opaque_google_news_id_kept_wrapped():
    c = src._make("https://news.google.com/rss/articles/AU_yqLOpaque123?oc=5", "T", "Pub", "google_news", NOW)
    assert c.via_google_news


def test_linkedin_items_dropped_at_source():
    assert src._make("https://www.linkedin.com/pulse/x", "T", "LI", "web_search", NOW) is None


def test_parse_relative_date():
    assert src.parse_date("3 days ago", NOW) == NOW - timedelta(days=3)
    assert src.parse_date(None, NOW) is None


def test_filter_window_dedupe_and_already_shared():
    c = contact(1)
    items = [
        cand("https://example.com/a?utm_source=x", title="Story A - Pub"),
        cand("https://www.example.com/a/", title="Story A copy"),           # same canonical URL
        cand("https://other.com/a2", title="Story A - Other Pub"),          # same title, other outlet
        cand("https://example.com/old", title="Old", days_ago=20),          # outside window
        cand("https://example.com/shared", title="Already sent"),
        Candidate(url="https://e.com/nodate", canonical_url="https://e.com/nodate", title="No date",
                  source="x", source_type="rss"),
    ]
    since = NOW - timedelta(days=14)
    kept, counts = mon.filter_candidates(items, c.id, [share(c, 40, url="https://example.com/shared")], since)
    assert [k.title for k in kept] == ["Story A - Pub"]
    assert counts == {"found": 6, "too_old_or_undated": 2, "duplicates": 2, "already_shared": 1}


def test_same_url_allowed_for_a_different_contact():
    a, b = contact(1), contact(2)
    since = NOW - timedelta(days=14)
    kept, _ = mon.filter_candidates([cand("https://example.com/s")], b.id,
                                    [share(a, 5, url="https://example.com/s")], since)
    assert len(kept) == 1


def test_real_url_preferred_over_google_news_wrapper():
    items = [cand("https://news.google.com/rss/articles/AU_x", title="Big news - Pub", gn=True),
             cand("https://pub.com/big", title="Big news - Pub")]
    kept, _ = mon.filter_candidates(items, "rec1", [], NOW - timedelta(days=14))
    assert len(kept) == 1 and not kept[0].via_google_news


# ---------------- selector: cooldown ----------------

@pytest.mark.parametrize("days_ago,blocked", [(20, True), (21, False), (0, True)])
def test_cooldown_boundary(days_ago, blocked):
    c = contact(1)
    sel = select([c], [scored(c)], [share(c, days_ago)], [], TODAY, Config())
    assert (len(sel.picks) == 0) is blocked
    if blocked:
        assert "cooldown" in sel.skipped[0].reason


@pytest.mark.parametrize("status", ["deleted", "skipped"])
def test_unsent_deleted_or_skipped_drafts_do_not_trigger_cooldown(status):
    c = contact(1)
    sel = select([c], [scored(c)], [share(c, 3, status=status)], [], TODAY, Config())
    assert len(sel.picks) == 1


def test_sent_share_cooldown_uses_sent_date():
    c = contact(1)
    s = share(c, 30, status="sent")
    s.sent_at = NOW - timedelta(days=10)
    sel = select([c], [scored(c)], [s], [], TODAY, Config())
    assert not sel.picks


def test_next_eligible_respected():
    c = contact(1, next_eligible=TODAY + timedelta(days=3))
    sel = select([c], [scored(c)], [], [], TODAY, Config())
    assert not sel.picks and "not eligible until" in sel.skipped[0].reason


# ---------------- selector: pause, email, one per contact ----------------

def test_paused_contact_skipped():
    c = contact(1, status="pause")
    sel = select([c], [scored(c)], [], [], TODAY, Config())
    assert not sel.picks and "pause" in sel.skipped[0].reason


def test_no_email_skipped():
    c = contact(1, email=False)
    sel = select([c], [scored(c)], [], [], TODAY, Config())
    assert not sel.picks and "no email" in sel.skipped[0].reason


def test_one_best_item_per_contact():
    c = contact(1)
    items = [scored(c, "https://a.com/1", 4), scored(c, "https://a.com/2", 5), scored(c, "https://a.com/3", 4)]
    sel = select([c], items, [], [], TODAY, Config())
    assert len(sel.picks) == 1 and sel.picks[0].item.candidate.url == "https://a.com/2"


# ---------------- selector: cap and priority ----------------

def test_weekly_cap_and_priority_order():
    cs = [
        contact(1, strength=1),
        contact(2, strength=2),
        contact(3, strength=3),
        contact(4, strength=4),
        contact(5, strength=5),
        contact(6, strength=2),   # has an open commitment from Alex -> top tier
        contact(7, strength=1),
    ]
    commitments = [Commitment(contact_id="rec6", owner="me", description="send deck", status="open"),
                   Commitment(contact_id="rec7", owner="them", description="intro", status="open")]
    kept = [scored(c, f"https://a.com/{c.id}", score=4) for c in cs]
    sel = select(cs, kept, [], commitments, TODAY, Config())
    # 7 eligible -> 5 picked: commitment, then 4-5, then 3, then others (ties: score, untouched, name)
    assert [p.item.contact_name for p in sel.picks] == ["Person 6", "Person 4", "Person 5", "Person 3", "Person 1"]
    assert [p.tier_name for p in sel.picks][:4] == ["open commitment", "strength 4-5", "strength 4-5", "strength 3"]
    capped = [s for s in sel.skipped if "weekly cap" in s.reason]
    assert len(capped) == 2


def test_ties_broken_by_score_then_longest_untouched():
    a = contact(1, strength=2, last_touch_days=5)
    b = contact(2, strength=2, last_touch_days=50)
    c = contact(3, strength=2, last_touch_days=5)
    cfg = Config()
    cfg.selector.weekly_cap = 2
    sel = select([a, b, c], [scored(a, score=4), scored(b, score=4), scored(c, score=5)], [], [], TODAY, cfg)
    assert [p.item.contact_name for p in sel.picks] == ["Person 3", "Person 2"]


# ---------------- backstop and overdue ----------------

def test_cadence_backstop():
    cs = [contact(1, strength=3, last_touch_days=42), contact(2, strength=3, last_touch_days=41),
          contact(3, strength=2, last_touch_days=90), contact(4, strength=4, last_touch_days=60, status="pause")]
    sel = select(cs, [], [], [], TODAY, Config())
    assert [b.contact_name for b in sel.backstop] == ["Person 1"]
    assert sel.light_touch_slots == 5


def test_overdue_commitments_listed():
    c = contact(1)
    cms = [Commitment(contact_id="rec1", owner="me", description="send deck", due=TODAY - timedelta(days=1)),
           Commitment(contact_id="rec1", owner="them", description="intro", due=TODAY + timedelta(days=1))]
    sel = select([c], [], [], cms, TODAY, Config())
    assert [o.description for o in sel.overdue] == ["send deck"]


# ---------------- monitor flow (no network, no LLM) ----------------

def test_run_monitor_threshold_paywall_and_flags(monkeypatch):
    c = contact(1, company="Acme")
    items = [cand("https://wsj.com/x", "Paywalled big one"), cand("https://blog.com/y", "Free good one"),
             cand("https://blog.com/z", "Meh one")]
    monkeypatch.setattr(src, "load_sources", lambda: {"feeds": [], "paywalled_domains": ["wsj.com"]})
    monkeypatch.setattr(src, "fetch_feeds", lambda feeds, log: [])
    monkeypatch.setattr(src, "google_news", lambda q, w, log: items)
    monkeypatch.setattr(mon.claude, "extract", lambda *a, **k: ScoreResult(
        scores=[ItemScore(item_id=0, score=5, reason="r"), ItemScore(item_id=1, score=4, reason="r"),
                ItemScore(item_id=2, score=3, reason="r"), ItemScore(item_id=99, score=5, reason="bogus id")],
        intro_matches=[IntroMatch(item_id=1, note="names a CMO they want to meet")]))
    mr = mon.run_monitor([c], [], Config(), _log(), today=NOW, use_web_search=False, check_paywall_pages=False)
    assert [(s.candidate.title, s.candidate.paywalled) for s in mr.kept] == [
        ("Paywalled big one", True), ("Free good one", False)]
    assert mr.below_threshold == 1 and len(mr.intro_flags) == 1
    assert [n.candidate.title for n in mr.near_misses] == ["Meh one"]  # the 3 is kept for the report only


def test_paywall_skip_policy(monkeypatch):
    c = contact(1)
    cfg = Config()
    cfg.monitor.paywall_policy = "skip"
    monkeypatch.setattr(src, "load_sources", lambda: {"feeds": [], "paywalled_domains": ["wsj.com"]})
    monkeypatch.setattr(src, "fetch_feeds", lambda feeds, log: [])
    monkeypatch.setattr(src, "google_news", lambda q, w, log: [cand("https://wsj.com/x")])
    monkeypatch.setattr(mon.claude, "extract", lambda *a, **k: ScoreResult(
        scores=[ItemScore(item_id=0, score=5, reason="r")], intro_matches=[]))
    mr = mon.run_monitor([c], [], cfg, _log(), today=NOW, use_web_search=False, check_paywall_pages=False)
    assert mr.kept == []


def test_http_refuses_linkedin_before_any_request():
    from pif.clients import http
    from pif.safety import BlockedHostError
    with pytest.raises(BlockedHostError):
        http.get("https://www.linkedin.com/in/someone")
