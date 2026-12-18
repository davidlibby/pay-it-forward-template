"""Plain-English run log: every run prints what it did and why, and keeps a copy in logs/."""

from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from pif.config import LOGS_DIR


class RunLog:
    def __init__(self, kind: str, dry_run: bool, to_file: bool = True, stream=None):
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        self.run_id = f"{kind}-{stamp}-{uuid4().hex[:4]}"
        self.kind = kind
        self.dry_run = dry_run
        self.lines: list[str] = []
        self.stream = stream if stream is not None else sys.stderr
        self.path: Path | None = None
        if to_file:
            LOGS_DIR.mkdir(exist_ok=True)
            self.path = LOGS_DIR / f"{self.run_id}.log"
        mode = "DRY RUN: nothing will be written" if dry_run else "LIVE run"
        self.say(f"Started {kind} ({mode}). Run id {self.run_id}.")

    def say(self, message: str) -> None:
        line = f"{datetime.now().strftime('%H:%M:%S')}  {message}"
        self.lines.append(line)
        print(line, file=self.stream)
        if self.path:
            with self.path.open("a") as f:
                f.write(line + "\n")

    def summary(self) -> str:
        return "\n".join(self.lines)
