"""Claim-before-act journal (pattern ported from coord-v5's dispatch journal).

Every outward action (send a message, run a wake command, notify the front
door) is CLAIMED in this file before it runs, then marked with its outcome.
A claim with no outcome means "we may or may not have acted": it is never
retried automatically; the caller turns it into an operator ask instead.
Message sends get exactly one same-id resend, and only after the read-back
has failed for `readback_cycles` polls (upstream: reuse the id "only when
retrying an uncertain send of the same content").

`fulcra-switchboard resolve` marks an entry `resolved` from another process
while the daemon runs. The daemon reloads the file each cycle, and every save
re-reads the file first so an on-disk `resolved` is never overwritten.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

from .envelope import parse_iso
from .store import atomic_write


class JournalError(RuntimeError):
    pass


def _read(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        # An unreadable journal must stop the daemon, not reset it: a reset
        # would forget claims and permit duplicate actions.
        raise JournalError(f"journal {path} is unreadable: {exc}") from exc
    if not isinstance(data, dict):
        raise JournalError(f"journal {path} is not an object")
    return data


class Journal:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.entries: dict = _read(self.path)

    def reload(self) -> None:
        self.entries = _read(self.path)

    def save(self) -> None:
        on_disk = _read(self.path)
        for key, entry in on_disk.items():
            if entry.get("state") == "resolved":
                self.entries[key] = entry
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
        entry.update(state=state, **{k: v for k, v in fields.items() if v is not None})
        self.save()

    def forget(self, key: str) -> None:
        self.entries.pop(key, None)
        on_disk = _read(self.path)
        on_disk.pop(key, None)
        on_disk.update({k: v for k, v in self.entries.items()})
        self.entries = on_disk
        atomic_write(self.path, json.dumps(self.entries, indent=1, sort_keys=True))

    def prune(self, now: datetime, *, retention_days: int) -> int:
        """Drop finished entries older than retention. Unknown or failed ones stay."""
        cutoff = now - timedelta(days=retention_days)
        drop = [k for k, e in self.entries.items()
                if e.get("state") in ("observed", "ran", "resolved")
                and (parse_iso(e.get("claimed_at", "")) or now) < cutoff]
        for k in drop:
            del self.entries[k]
        if drop:
            self.save()
        return len(drop)
