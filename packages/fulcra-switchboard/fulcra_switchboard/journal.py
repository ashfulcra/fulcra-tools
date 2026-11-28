"""Claim-before-act journal (pattern ported from coord-v5's dispatch journal).

Every outward action (send a message, run a wake command, notify the front
door) is CLAIMED in this file before it runs, then marked with its outcome.
A claim with no outcome means "we may or may not have acted": it is never
retried automatically; the caller turns it into an operator ask instead.
Message sends get exactly one same-id resend, and only after the read-back
has failed for `readback_cycles` polls (upstream: reuse the id "only when
retrying an uncertain send of the same content").
"""
from __future__ import annotations

import json
from pathlib import Path

from .store import atomic_write


class Journal:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.entries: dict = {}
        if self.path.exists():
            # An unreadable journal must stop the daemon, not reset it: a reset
            # would forget claims and permit duplicate actions.
            self.entries = json.loads(self.path.read_text(encoding="utf-8"))

    def save(self) -> None:
        atomic_write(self.path, json.dumps(self.entries, indent=1, sort_keys=True))

    def get(self, key: str) -> dict:
        return self.entries.get(key, {})

    def claim(self, key: str, **fields) -> bool:
        """True if newly claimed. Saved BEFORE the caller acts."""
        if key in self.entries:
            return False
        self.entries[key] = {"state": "claimed", **fields}
        self.save()
        return True

    def mark(self, key: str, state: str, **fields) -> None:
        entry = self.entries.setdefault(key, {})
        entry.update(state=state, **fields)
        self.save()
