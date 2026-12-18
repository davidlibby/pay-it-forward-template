"""Thin wrapper over the Anthropic SDK for structured extraction.

Uses server-side refusal fallbacks ("default" routing) so a safety-classifier
false positive on Sonnet 5.5 is retried on a fallback model instead of failing.
"""

from __future__ import annotations

import time
from typing import TypeVar

import anthropic
from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)

_client: anthropic.Anthropic | None = None


class ClaudeError(RuntimeError):
    pass


def client() -> anthropic.Anthropic:
    global _client
    if _client is None:
        from pif.config import load_config
        load_config()  # loads .env first
        # Resolves ANTHROPIC_API_KEY, or an `ant auth login` profile locally.
        # A stalled connection fails after 3 minutes instead of the SDK's 10, and the SDK
        # itself retries connection errors, 429s and 5xx three times with backoff.
        _client = anthropic.Anthropic(timeout=180.0, max_retries=3)
    return _client


def extract(model: str, system: str, user: str, schema: type[T], max_tokens: int = 16000) -> T:
    """Ask Claude for a response that validates against `schema`.

    If the network is down even after the SDK's own retries, waits 30s and tries once more.
    """
    try:
        return _extract(model, system, user, schema, max_tokens)
    except _NetworkError:
        time.sleep(RETRY_WAIT_SECONDS)
        try:
            return _extract(model, system, user, schema, max_tokens)
        except _NetworkError as e:
            raise ClaudeError("Could not reach the Claude API (network), even after a retry.") from e


RETRY_WAIT_SECONDS = 30


class _NetworkError(ClaudeError):
    pass


def _extract(model: str, system: str, user: str, schema: type[T], max_tokens: int) -> T:
    try:
        resp = client().beta.messages.parse(
            model=model,
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": user}],
            output_format=schema,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
    except anthropic.AuthenticationError as e:
        raise ClaudeError(
            "Claude API credentials missing or invalid. Run `ant auth login` or set ANTHROPIC_API_KEY."
        ) from e
    except anthropic.RateLimitError as e:
        raise ClaudeError("Claude API rate limit hit; try again in a minute.") from e
    except anthropic.APIStatusError as e:
        raise ClaudeError(f"Claude API error {e.status_code}: {e.message}") from e
    except anthropic.APIConnectionError as e:
        raise _NetworkError("Could not reach the Claude API (network).") from e

    if resp.stop_reason == "refusal":
        cat = getattr(resp.stop_details, "category", None) if resp.stop_details else None
        raise ClaudeError(f"Claude declined this request (category: {cat}).")
    if resp.stop_reason == "max_tokens":
        raise ClaudeError("Claude's answer was cut off (max_tokens). Input may be too long.")
    if resp.parsed_output is None:
        raise ClaudeError("Claude returned no structured output.")
    return resp.parsed_output
