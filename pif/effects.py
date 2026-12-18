"""The single gate for every external write.

Every Airtable/Gmail/Todoist write and every git commit must go through
`Effects.write`. In dry-run mode it logs what it would have done and returns a
fake id; the real function is never called. Tests assert this.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable
from uuid import uuid4

from pif.log import RunLog


@dataclass
class Effects:
    dry_run: bool
    log: RunLog
    performed: list[str] = field(default_factory=list)  # descriptions of real writes
    planned: list[str] = field(default_factory=list)  # descriptions skipped by dry-run

    def write(self, description: str, fn: Callable[..., Any], *args, **kwargs) -> Any:
        if self.dry_run:
            self.planned.append(description)
            self.log.say(f"[dry-run] Would {description}.")
            return {"id": f"dry-{uuid4().hex[:8]}"}
        result = fn(*args, **kwargs)
        self.performed.append(description)
        self.log.say(f"Did: {description}.")
        return result
