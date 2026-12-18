"""Hard rules enforced in code.

1. Sensitive personal details (health, family hardship, personal finances,
   politics, religion) are never stored, even if Claude returns them.
2. LinkedIn is never fetched or linked (ToS risk).
3. Nothing is ever sent: see pif/clients/gmail.py (Phase 3) for the allowlist proxy.
"""

from __future__ import annotations

import re
from urllib.parse import urlparse

SENSITIVE: dict[str, list[str]] = {
    "health": [
        r"diagnos\w*", r"cancer", r"chemo\w*", r"tumou?r", r"surger(y|ies)", r"hospitali[sz]\w*",
        r"in (the )?hospital", r"illness", r"sick leave", r"medical leave", r"therap(y|ist)",
        r"depress(ed|ion)", r"anxiety", r"mental health", r"adhd", r"autis(m|tic)", r"pregnan\w*",
        r"miscarr\w*", r"ivf", r"fertility", r"rehab", r"sober", r"sobriety", r"addict\w*",
        r"disabilit\w*", r"medication", r"heart attack", r"stroke", r"burn ?out",
    ],
    "family hardship": [
        r"divorc\w*", r"separat(ed|ion) from", r"custody", r"passed away", r"died", r"death in",
        r"funeral", r"bereave\w*", r"grie(f|ving)", r"widow\w*", r"estranged", r"caregiv\w*",
        r"terminal(ly)?", r"hospice",
    ],
    "finances": [
        r"bankrupt\w*", r"foreclos\w*", r"(in|of) debt", r"debts?\b", r"mortgage", r"broke\b",
        r"can'?t pay", r"laid off", r"lost (his|her|their|my) job", r"unemploy\w*", r"salary",
        r"net worth", r"credit score", r"money (trouble|problems)",
    ],
    "politics": [
        r"democrat\w*", r"republican\w*", r"\bliberal\b", r"\bconservative\b", r"maga", r"trump",
        r"biden", r"harris", r"\bvot(e|ed|ing|er)\b", r"political", r"politics", r"\bgop\b",
        r"progressive",
    ],
    "religion": [
        r"church", r"mosque", r"synagogue", r"temple", r"religio\w*", r"\bfaith\b", r"pray\w*",
        r"christian", r"muslim", r"jewish", r"catholic", r"mormon", r"\bhindu", r"buddhis\w*",
        r"evangelical", r"bible", r"quran", r"koran", r"torah", r"ramadan",
    ],
}

_PATTERNS = {
    cat: re.compile(r"\b(?:" + "|".join(words) + r")", re.IGNORECASE)
    for cat, words in SENSITIVE.items()
}

# Business fields (what they sell, ICP, topics...) legitimately mention words like
# "health" or "debt" (a healthtech or fintech company). There we only flag a
# sensitive term when it is about a person: same sentence as a personal word.
_PERSONAL = re.compile(
    r"\b(he|she|his|her|hers|him|they|their|them|i|my|me|wife|husband|partner|son|daughter|"
    r"kids?|child(ren)?|mom|mother|dad|father|brother|sister|family)\b",
    re.IGNORECASE,
)


def sensitive_categories(text: str, personal_only: bool = False) -> list[str]:
    """Return the sensitive categories found in text ([] if clean)."""
    if not text:
        return []
    found: list[str] = []
    sentences = re.split(r"(?<=[.!?;])\s+|\n", text) if personal_only else [text]
    for sentence in sentences:
        if personal_only and not _PERSONAL.search(sentence):
            continue
        for cat, pat in _PATTERNS.items():
            if pat.search(sentence) and cat not in found:
                found.append(cat)
    return found


def scrub_text(text: str | None, personal_only: bool = False) -> tuple[str | None, list[str]]:
    """Drop every sentence that contains a sensitive detail. Returns (clean_text, categories)."""
    if not text:
        return text, []
    kept, cats = [], []
    for sentence in re.split(r"(?<=[.!?;])\s+|\n", text):
        found = sensitive_categories(sentence, personal_only=personal_only)
        if found:
            cats.extend(c for c in found if c not in cats)
        elif sentence.strip():
            kept.append(sentence.strip())
    return (" ".join(kept) or None), cats


def scrub_list(items: list[str], personal_only: bool = False) -> tuple[list[str], list[str]]:
    kept, cats = [], []
    for item in items:
        found = sensitive_categories(item, personal_only=personal_only)
        if found:
            cats.extend(c for c in found if c not in cats)
        else:
            kept.append(item)
    return kept, cats


# ---------- LinkedIn / blocked hosts ----------

BLOCKED_HOSTS = ("linkedin.com", "lnkd.in")


def is_blocked_url(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return any(host == h or host.endswith("." + h) for h in BLOCKED_HOSTS)


class BlockedHostError(RuntimeError):
    pass


def assert_allowed_url(url: str) -> None:
    if is_blocked_url(url):
        raise BlockedHostError(f"Refusing to touch {url}: LinkedIn is off-limits (ToS).")
