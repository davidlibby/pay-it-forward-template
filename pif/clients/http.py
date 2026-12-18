"""The only way this project fetches web pages. Refuses LinkedIn (ToS) before any request."""

from __future__ import annotations

import httpx

from pif.safety import assert_allowed_url

UA = "Mozilla/5.0 (compatible; pay-it-forward/0.1; personal news reader)"
_client: httpx.Client | None = None


def client() -> httpx.Client:
    global _client
    if _client is None:
        _client = httpx.Client(headers={"User-Agent": UA}, timeout=15.0, follow_redirects=True)
    return _client


def get(url: str, **kw) -> httpx.Response:
    assert_allowed_url(url)
    resp = client().get(url, **kw)
    assert_allowed_url(str(resp.url))  # a redirect into LinkedIn is refused too
    return resp
