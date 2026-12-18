"""Paywall detection: known domains, plus the schema.org isAccessibleForFree flag on the page."""

from __future__ import annotations

import re
from urllib.parse import urlparse

from pif.clients import http

_FREE_FALSE = re.compile(r'"isAccessibleForFree"\s*:\s*"?(false|False|FALSE)"?')


def domain_is_paywalled(url: str, paywalled_domains: list[str]) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return any(host == d or host.endswith("." + d) for d in paywalled_domains)


def page_is_paywalled(url: str) -> bool | None:
    """True/False if the page says so; None if we couldn't tell (fetch failed)."""
    try:
        r = http.get(url)
    except Exception:
        return None
    if r.status_code in (401, 402):  # 403 is usually bot-blocking, not a paywall
        return True
    if r.status_code >= 400:
        return None
    return bool(_FREE_FALSE.search(r.text[:400_000]))


def is_paywalled(url: str, paywalled_domains: list[str], check_page: bool = True) -> bool:
    if domain_is_paywalled(url, paywalled_domains):
        return True
    return bool(check_page and page_is_paywalled(url))
