"""URL canonicalization and dedupe keys.

Two links to the same article (tracking params, www., trailing slash, AMP,
Google News wrapper) must collapse to one canonical URL, so the same article
is never shared twice with the same person.
"""

from __future__ import annotations

import base64
import hashlib
import re
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

TRACKING_PARAMS = {
    "fbclid", "gclid", "dclid", "msclkid", "mc_cid", "mc_eid", "ref", "ref_src", "ref_url",
    "cmpid", "igshid", "_hsenc", "_hsmi", "mkt_tok", "src", "source", "share", "sh", "smid",
    "s_cid", "spm", "trk", "via", "oc", "guccounter", "guce_referrer", "guce_referrer_sig",
    "taid", "cid", "ito", "sr_share", "utm",
}


def canonical_url(url: str) -> str:
    p = urlparse(url.strip())
    scheme = "https" if p.scheme in ("http", "https", "") else p.scheme
    host = (p.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    if host.startswith("amp."):
        host = host[4:]
    path = re.sub(r"/+", "/", p.path or "/")
    path = re.sub(r"/amp/?$", "", path) or "/"
    if len(path) > 1:
        path = path.rstrip("/")
    query = sorted(
        (k, v) for k, v in parse_qsl(p.query, keep_blank_values=False)
        if not k.lower().startswith("utm_") and k.lower() not in TRACKING_PARAMS
    )
    port = f":{p.port}" if p.port and p.port not in (80, 443) else ""
    return urlunparse((scheme, host + port, path, "", urlencode(query), ""))


def url_hash(canonical: str) -> str:
    return hashlib.sha1(canonical.encode()).hexdigest()[:16]


def dedupe_key(contact_id: str, canonical: str) -> str:
    return f"{contact_id}|{url_hash(canonical)}"


def title_key(title: str) -> str:
    """Normalized title, for collapsing the same story syndicated at different URLs."""
    t = re.sub(r"\s[-|–—]\s[^-|–—]+$", "", title or "")  # drop " - Publisher" suffix
    return re.sub(r"[^a-z0-9]+", " ", t.lower()).strip()


def is_google_news(url: str) -> bool:
    return (urlparse(url).hostname or "").endswith("news.google.com")


def decode_google_news(url: str) -> str | None:
    """Recover the publisher URL from an older-style Google News article id (offline, no request).

    Newer ids are opaque; those return None and the caller keeps the Google News link.
    """
    m = re.search(r"/articles/([A-Za-z0-9_-]+)", url)
    if not m:
        return None
    token = m.group(1)
    try:
        raw = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4))
    except Exception:
        return None
    found = re.search(rb"https?://[\x21-\x7e]+", raw)
    if not found:
        return None
    candidate = found.group(0).decode("ascii", "ignore")
    # protobuf may append a length byte + another field; cut at the first non-URL-ish byte run
    candidate = re.split(r"[\x00-\x20]", candidate)[0]
    return candidate if "." in (urlparse(candidate).hostname or "") else None
