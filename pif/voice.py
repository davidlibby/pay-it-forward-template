"""Learn the owner's voice from their edits: proposes style notes and appends them to voice.md.

The scheduled workflow commits voice.md afterwards; in dry-run nothing is written.
"""

from __future__ import annotations

import re
from datetime import date

from pydantic import BaseModel, Field

from pif.clients import claude
from pif.config import ROOT, Config, prompt
from pif.effects import Effects
from pif.feedback import Edit
from pif.log import RunLog
from pif.safety import sensitive_categories

VOICE = ROOT / "voice.md"


class VoiceNotes(BaseModel):
    notes: list[str] = Field(default_factory=list, max_length=3)


def clean(notes: list[str], names: list[str]) -> list[str]:
    """Drop notes that mention a person, a URL or an email address, or that touch sensitive topics."""
    keep = []
    for n in notes:
        n = n.strip().lstrip("-• ").strip()
        low = n.lower()
        if not n or re.search(r"https?://|www\.|@", n) or sensitive_categories(n):
            continue
        if any(part.lower() in low for name in names for part in name.split() if len(part) > 2):
            continue
        keep.append(n)
    return keep


def learn(edits: list[Edit], cfg: Config, effects: Effects, log: RunLog, path=VOICE) -> list[str]:
    if not edits:
        return []
    current = path.read_text()
    pairs = "\n\n".join(f"PAIR {i + 1}\nDRAFTED:\n{e.drafted}\n\nSENT:\n{e.sent}" for i, e in enumerate(edits[:10]))
    try:
        out = claude.extract(cfg.models.drafting, prompt("voice_learn", cfg.owner),
                             pairs + "\n\nCURRENT VOICE NOTES:\n" + current, VoiceNotes, max_tokens=2000)
    except claude.ClaudeError as e:
        log.say(f"Voice learning skipped: {e}")
        return []
    notes = clean(out.notes, [e.contact_name for e in edits])
    if not notes:
        log.say(f"Voice learning: looked at {len(edits)} edited draft(s); no new pattern worth noting.")
        return []
    block = "".join(f"- ({date.today().isoformat()}) {n}\n" for n in notes)

    def _append():
        text = path.read_text()
        path.write_text(text.rstrip("\n") + "\n" + block)

    effects.write(f"add {len(notes)} style note(s) to voice.md: {notes}", _append)
    return notes
