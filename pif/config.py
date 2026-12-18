"""Loads config.yaml and .env. Everything tunable lives in config.yaml, secrets in .env."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parent.parent
PROMPTS_DIR = ROOT / "prompts"
LOGS_DIR = ROOT / "logs"


class Models(BaseModel):
    intake: str = "claude-sonnet-5-5"
    scoring: str = "claude-sonnet-5-5"
    drafting: str = "claude-sonnet-5-5"


class SelectorCfg(BaseModel):
    cooldown_days: int = 21
    weekly_cap: int = 5
    min_score: int = 4


class MonitorCfg(BaseModel):
    window_days: int = 14
    paywall_policy: str = "label"


class BackstopCfg(BaseModel):
    min_strength: int = 3
    untouched_min_days: int = 42
    untouched_max_days: int = 56


class IntakeCfg(BaseModel):
    default_commitment_due_days: int = 7


class OwnerCfg(BaseModel):
    """Who runs this copy. Prompts, drafts and the draft checks all use these."""
    name: str = "Your Name"            # full name, e.g. "Pat Lee"
    sign_off: str = ""                 # how emails end, e.g. "Pat"; defaults to the first name
    company: str = ""                  # optional, e.g. "Acme"; drafts may never pitch it
    about: str = ""                    # optional one line, e.g. "founder of Acme, a design studio"

    @property
    def first(self) -> str:
        return self.sign_off.strip() or self.name.split()[0]


class Config(BaseModel):
    owner: OwnerCfg = OwnerCfg()
    models: Models = Models()
    referral_terms_default: str = ""
    selector: SelectorCfg = SelectorCfg()
    monitor: MonitorCfg = MonitorCfg()
    cadence_backstop: BackstopCfg = BackstopCfg()
    intake: IntakeCfg = IntakeCfg()


@lru_cache
def _load_env() -> None:
    # .env.google first: load_dotenv never overrides a key that's already set, so an empty
    # GOOGLE_REFRESH_TOKEN= line left in .env can't mask the real token.
    load_dotenv(ROOT / ".env.google")  # Gmail refresh token, written by `pif auth google`
    load_dotenv(ROOT / ".env")


@lru_cache
def load_config(path: Path | None = None) -> Config:
    _load_env()
    p = path or ROOT / "config.yaml"
    data = yaml.safe_load(p.read_text()) if p.exists() else {}
    return Config.model_validate(data or {})


def env(name: str, required: bool = True) -> str | None:
    _load_env()
    val = os.environ.get(name) or None
    if required and not val:
        raise RuntimeError(
            f"Missing {name}. Add it to .env (see .env.example) or to GitHub Actions secrets."
        )
    if val and name == "AIRTABLE_BASE_ID":
        # Accept a pasted Airtable URL: keep just the appXXXXXXXXXXXXXX part.
        import re
        m = re.search(r"app[A-Za-z0-9]{14}", val)
        if not m:
            raise RuntimeError("AIRTABLE_BASE_ID should look like appXXXXXXXXXXXXXX (from the base's URL).")
        val = m.group(0)
    return val


def owner_tokens(owner: OwnerCfg) -> dict[str, str]:
    about = owner.about.strip().rstrip(".")
    return {
        "{owner_name}": owner.name,
        "{owner_first}": owner.first,
        "{owner_intro}": owner.name + (f", {about}" if about else ""),
        "{owner_about}": f"{owner.first} is {about}." if about else "",
    }


def prompt(name: str, owner: OwnerCfg | None = None) -> str:
    """Read a prompt and fill in the owner's details ({owner_name}, {owner_first}, ...)."""
    text = (PROMPTS_DIR / f"{name}.md").read_text()
    for token, value in owner_tokens(owner or load_config().owner).items():
        text = text.replace(token, value)
    return text
