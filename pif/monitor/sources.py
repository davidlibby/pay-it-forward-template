"""Where candidates come from: Google News RSS, your feeds (sources.yaml), and Claude web search."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote_plus

import feedparser
import yaml
from dateutil import parser as dateparser

from pif.clients import http
from pif.config import ROOT, Config, prompt
from pif.log import RunLog
from pif.models import Candidate, Contact
from pif.monitor.canonical import canonical_url, decode_google_news, is_google_news
from pif.safety import is_blocked_url


def load_sources(path: Path | None = None) -> dict:
    p = path or ROOT / "sources.yaml"
    data = yaml.safe_load(p.read_text()) or {}
    data.setdefault("feeds", [])
    data.setdefault("paywalled_domains", [])
    return data


def _when(entry) -> datetime | None:
    for key in ("published_parsed", "updated_parsed"):
        t = entry.get(key)
        if t:
            return datetime(*t[:6], tzinfo=timezone.utc)
    return None


def parse_date(text: str | None, now: datetime) -> datetime | None:
    """Parse '2026-12-05', 'Dec 5, 2026' or '3 days ago'. None if unknown."""
    if not text:
        return None
    m = re.match(r"\s*(\d+)\s+(minute|hour|day|week)s?\s+ago", text, re.I)
    if m:
        from datetime import timedelta
        n, unit = int(m.group(1)), m.group(2).lower()
        return now - timedelta(**{unit + "s": n})
    try:
        d = dateparser.parse(text, fuzzy=True)
    except (ValueError, OverflowError):
        return None
    if d and d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d


def _make(url: str, title: str, source: str, stype: str, published, snippet=None,
          source_url: str | None = None) -> Candidate | None:
    if not url or is_blocked_url(url):
        return None
    via_gn = False
    if is_google_news(url):
        decoded = decode_google_news(url)
        if decoded and not is_blocked_url(decoded):
            url = decoded
        else:
            via_gn = True
    return Candidate(url=url, canonical_url=canonical_url(url), title=title.strip(), source=source,
                     source_url=source_url, source_type=stype, published=published, snippet=(snippet or "")[:400] or None,
                     via_google_news=via_gn)


# ---------- Google News RSS ----------

def google_news_queries(contact: Contact) -> list[str]:
    qs = []
    if contact.company:
        qs.append(f'"{contact.company}"')
    # One plain keyword query per topic: exact-phrase matches on long topics return nothing.
    qs += [t for t in contact.topics[:8] if t.strip()]
    return qs


def google_news(query: str, window_days: int, log: RunLog, per_query: int = 8) -> list[Candidate]:
    url = (f"https://news.google.com/rss/search?q={quote_plus(query + f' when:{window_days}d')}"
           "&hl=en-US&gl=US&ceid=US:en")
    import time
    r = None
    for attempt in range(3):
        time.sleep(1.0 + 4.0 * attempt)  # be polite; back off harder after a 429/503
        try:
            r = http.get(url)
        except Exception as e:
            log.say(f"Google News query failed ({query}): {e.__class__.__name__}. Skipping it.")
            return []
        if r.status_code not in (429, 503):
            break
    if r is None or r.status_code >= 400:
        log.say(f"Google News query failed ({query}): HTTP {r.status_code if r else '?'}. Skipping it.")
        return []
    out = []
    for e in feedparser.parse(r.content).entries[:per_query]:  # Google orders by relevance
        source = e.get("source") or {}
        c = _make(e.get("link", ""), e.get("title", ""), source.get("title") or "Google News", "google_news",
                  _when(e), e.get("summary"), source_url=source.get("href"))
        if c:
            out.append(c)
    return out


# ---------- Your feeds (sources.yaml) ----------

def fetch_feeds(feeds: list[dict], log: RunLog) -> list[Candidate]:
    out = []
    for f in feeds:
        if f.get("active") is False:
            continue
        try:
            r = http.get(f["url"])
            r.raise_for_status()
            parsed = feedparser.parse(r.content)
        except Exception as e:
            log.say(f"Feed '{f.get('name')}' failed: {e.__class__.__name__}. Skipping it this week.")
            continue
        n = 0
        for e in parsed.entries:
            c = _make(e.get("link", ""), e.get("title", ""), f.get("name", "feed"),
                      f.get("type", "rss"), _when(e), e.get("summary"))
            if c:
                out.append(c)
                n += 1
        log.say(f"Feed '{f.get('name')}': {n} items.")
    return out


def keyword_prefilter(items: list[Candidate], contact: Contact, limit: int = 15) -> list[Candidate]:
    """Cheap pre-filter for shared feeds: keep items sharing words with the contact's topics."""
    words = {w for t in contact.topics for w in re.findall(r"[a-z]{4,}", t.lower())}
    words -= {"with", "from", "that", "this", "their", "companies", "company", "strategy"}
    scored = []
    for it in items:
        text = f"{it.title} {it.snippet or ''}".lower()
        hits = sum(1 for w in words if w in text)
        if hits:
            scored.append((hits, it))
    scored.sort(key=lambda x: -x[0])
    return [it for _, it in scored[:limit]]


# ---------- Claude web search ----------

def web_search(contact: Contact, cfg: Config, since: datetime, log: RunLog, max_searches: int = 4) -> list[Candidate]:
    from pif.clients import claude as cl
    import anthropic

    about = (
        f"Contact: {contact.name}, {contact.role or ''} {('at ' + contact.company) if contact.company else ''}\n"
        f"What they sell: {contact.what_they_sell or '-'}\nTheir customers: {contact.icp or '-'}\n"
        f"They want to meet: {contact.wants_to_meet or '-'}\nTopics they care about:\n"
        + "\n".join(f"- {t}" for t in contact.topics)
    )
    user = prompt("web_search", cfg.owner).replace("{since}", since.date().isoformat()) + "\n\n" + about
    messages = [{"role": "user", "content": user}]
    tools = [{"type": "web_search_20260318", "name": "web_search", "max_uses": max_searches}]
    raw_results: dict[str, dict] = {}
    final_text = ""
    try:
        for _ in range(4):  # resume on pause_turn
            resp = cl.client().messages.create(model=cfg.models.scoring, max_tokens=8000,
                                               messages=messages, tools=tools)
            for b in resp.content:
                if b.type == "web_search_tool_result" and isinstance(b.content, list):
                    for r in b.content:
                        raw_results[r.url] = {"title": r.title, "page_age": getattr(r, "page_age", None)}
                elif b.type == "text":
                    final_text += b.text
            if resp.stop_reason != "pause_turn":
                break
            messages = messages + [{"role": "assistant", "content": resp.content}]
    except anthropic.APIError as e:
        log.say(f"Web search failed for {contact.name}: {e.__class__.__name__}. Using RSS sources only.")
        return []

    now = datetime.now(timezone.utc)
    picks = {p.get("url"): p for p in _json_list(final_text) if p.get("url") in raw_results}
    out = []
    for url, raw in raw_results.items():  # only URLs the search actually returned
        p = picks.get(url, {})
        published = parse_date(p.get("published"), now) or parse_date(raw["page_age"], now)
        c = _make(url, p.get("title") or raw["title"] or url, p.get("publisher") or _host(url),
                  "web_search", published, p.get("summary"))
        if c:
            out.append(c)
    log.say(f"Web search for {contact.name}: {len(raw_results)} results, {len(picks)} highlighted by Claude.")
    return out


def _host(url: str) -> str:
    from urllib.parse import urlparse
    h = (urlparse(url).hostname or "web").lower()
    return h[4:] if h.startswith("www.") else h


def _json_list(text: str) -> list[dict]:
    m = re.search(r"\[\s*{.*}\s*\]", text, re.S)
    if not m:
        return []
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError:
        return []
    return [d for d in data if isinstance(d, dict)]
