"""MONITOR: for each active contact, gather the last 14 days of items, filter in code, score with Claude.

Code-enforced filters (in this order):
  LinkedIn dropped -> outside the 14-day window dropped -> canonical-URL and same-title dedupe
  -> anything already shared with this contact dropped -> scored by Claude -> keep only min_score+
  -> paywall check (label or skip, per config.yaml)
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from pydantic import BaseModel, Field

from pif.clients import claude
from pif.config import Config, prompt
from pif.log import RunLog
from pif.models import Candidate, Contact, IntroFlag, ScoreResult, Scored, Share
from pif.monitor import paywall
from pif.monitor import sources as src
from pif.monitor.canonical import dedupe_key, title_key

MAX_ITEMS_TO_SCORE = 60


class MonitorResult(BaseModel):
    kept: list[Scored] = Field(default_factory=list)          # score >= min_score
    below_threshold: int = 0
    near_misses: list[Scored] = Field(default_factory=list)   # scored one below the bar; report only
    intro_flags: list[IntroFlag] = Field(default_factory=list)
    stats: dict[str, dict] = Field(default_factory=dict)      # per contact counts, for the report


def filter_candidates(items: list[Candidate], contact_id: str, shares: list[Share],
                      since: datetime) -> tuple[list[Candidate], dict]:
    """Pure function: window, dedupe, already-shared. Returns (kept, counts)."""
    counts = {"found": len(items), "too_old_or_undated": 0, "duplicates": 0, "already_shared": 0}
    shared_keys = {s.dedupe_key for s in shares if s.contact_id == contact_id}
    shared_canon = {s.canonical_url for s in shares if s.contact_id == contact_id}
    seen_urls: set[str] = set()
    seen_titles: set[str] = set()
    kept = []
    # Prefer items with a real publisher URL over Google News-wrapped ones for the same story.
    for c in sorted(items, key=lambda c: c.via_google_news):
        if c.published is None or c.published < since:
            counts["too_old_or_undated"] += 1
            continue
        tkey = title_key(c.title)
        if c.canonical_url in seen_urls or (tkey and tkey in seen_titles):
            counts["duplicates"] += 1
            continue
        if dedupe_key(contact_id, c.canonical_url) in shared_keys or c.canonical_url in shared_canon:
            counts["already_shared"] += 1
            continue
        seen_urls.add(c.canonical_url)
        if tkey:
            seen_titles.add(tkey)
        kept.append(c)
    return kept, counts


def score(contact: Contact, items: list[Candidate], cfg: Config, today: datetime) -> ScoreResult:
    profile = (
        f"TODAY: {today.date().isoformat()}\n"
        f"CONTACT: {contact.name} | {contact.role or '-'} | {contact.company or '-'}\n"
        f"What they sell: {contact.what_they_sell or '-'}\nTheir customers (ICP): {contact.icp or '-'}\n"
        f"Wants to meet: {contact.wants_to_meet or '-'}\nTopics:\n" + "\n".join(f"- {t}" for t in contact.topics)
    )
    lines = [
        f"[{i}] {c.title} | {c.source} | {c.published.date() if c.published else '?'} | {c.snippet or ''}"
        for i, c in enumerate(items)
    ]
    user = profile + "\n\nITEMS:\n" + "\n".join(lines)
    return claude.extract(cfg.models.scoring, prompt("score", cfg.owner), user, ScoreResult)


def run_monitor(contacts: list[Contact], shares: list[Share], cfg: Config, log: RunLog,
                today: datetime | None = None, use_web_search: bool = True,
                check_paywall_pages: bool = True) -> MonitorResult:
    now = today or datetime.now(timezone.utc)
    since = now - timedelta(days=cfg.monitor.window_days)
    sources_cfg = src.load_sources()
    result = MonitorResult()

    feed_items = src.fetch_feeds(sources_cfg["feeds"], log)

    for contact in contacts:
        if contact.status != "active":
            log.say(f"Skipped {contact.name}: status is '{contact.status}'.")
            continue
        if not contact.topics:
            log.say(f"Skipped {contact.name}: no topics on file.")
            continue
        # Order matters only when trimming to MAX_ITEMS_TO_SCORE: curated sources first.
        items: list[Candidate] = []
        if use_web_search:
            items += src.web_search(contact, cfg, since, log)
        items += src.keyword_prefilter(feed_items, contact)
        for q in src.google_news_queries(contact):
            items += src.google_news(q, cfg.monitor.window_days, log)

        kept, counts = filter_candidates(items, contact.id, shares, since)
        to_score = kept[:MAX_ITEMS_TO_SCORE]
        log.say(f"{contact.name}: found {counts['found']}, dropped {counts['too_old_or_undated']} old/undated, "
                f"{counts['duplicates']} duplicates, {counts['already_shared']} already shared; scoring {len(to_score)}.")
        counts.update(scored=len(to_score), kept=0)
        result.stats[contact.name] = counts
        if not to_score:
            continue

        try:
            sr = score(contact, to_score, cfg, now)
        except claude.ClaudeError as e:
            log.say(f"Scoring failed for {contact.name}: {e} Skipping them this week.")
            continue

        for s in sr.scores:
            if not 0 <= s.item_id < len(to_score):
                continue
            cand = to_score[s.item_id]
            if s.score < cfg.selector.min_score:
                result.below_threshold += 1
                if s.score == cfg.selector.min_score - 1:
                    result.near_misses.append(Scored(contact_id=contact.id, contact_name=contact.name,
                                                     candidate=cand, score=s.score, reason=s.reason,
                                                     matched_topic=s.matched_topic))
                continue
            cand.paywalled = paywall.is_paywalled(
                cand.url, sources_cfg["paywalled_domains"],
                check_page=check_paywall_pages and not cand.via_google_news)
            if cand.paywalled and cfg.monitor.paywall_policy == "skip":
                log.say(f"Skipped paywalled item for {contact.name}: {cand.title}")
                continue
            result.kept.append(Scored(contact_id=contact.id, contact_name=contact.name, candidate=cand,
                                      score=s.score, reason=s.reason, matched_topic=s.matched_topic))
            counts["kept"] += 1
        for m in sr.intro_matches:
            if 0 <= m.item_id < len(to_score):
                c = to_score[m.item_id]
                result.intro_flags.append(IntroFlag(contact_id=contact.id, contact_name=contact.name,
                                                    title=c.title, url=c.url, note=m.note))
        near = sum(1 for n in result.near_misses if n.contact_id == contact.id)
        log.say(f"{contact.name}: {counts['kept']} items scored {cfg.selector.min_score}+"
                + (f" ({near} near misses at {cfg.selector.min_score - 1})." if near else "."))
    return result
