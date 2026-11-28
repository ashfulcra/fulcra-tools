"""The switchboard's local message store and read cursor.

The cursor is a watermark plus an overlap window: each poll reads
[watermark - overlap, now - 5s] and dedups by message_id, because producer
`sent_at` and record ids are not a total order and ingestion lags. The store
keeps only the fields the fold needs (no bodies), so the fold is a pure
function of the store. Concept ported from the coord-mesh cursor
(packages/coord-mesh/README.md: watermark + ledger, anchored to what was read).

Writes are atomic (temp file + rename). An unreadable store is an error the
caller must surface, never a fresh empty start.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from .envelope import Message, parse_iso

VERSION = 1


class StoreError(RuntimeError):
    pass


def atomic_write(path: Path, text: str, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.chmod(tmp, mode)
    os.replace(tmp, path)


class Store:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.watermark: Optional[str] = None
        self.first_read: Optional[str] = None
        self.messages: dict = {}
        self.quarantined: dict = {}
        self.meta: dict = {}

    @classmethod
    def open(cls, path: Path) -> "Store":
        store = cls(path)
        if not store.path.exists():
            return store
        try:
            raw = json.loads(store.path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise StoreError(f"store {store.path} is unreadable: {exc}") from exc
        if not isinstance(raw, dict) or raw.get("version") != VERSION:
            raise StoreError(f"store {store.path} has an unknown version")
        store.watermark = raw.get("watermark")
        store.first_read = raw.get("first_read")
        store.messages = {mid: Message.from_dict(d) for mid, d in (raw.get("messages") or {}).items()}
        store.quarantined = dict(raw.get("quarantined") or {})
        store.meta = dict(raw.get("meta") or {})
        return store

    def save(self) -> None:
        atomic_write(self.path, json.dumps({
            "version": VERSION,
            "watermark": self.watermark,
            "first_read": self.first_read,
            "messages": {mid: m.to_dict() for mid, m in sorted(self.messages.items())},
            "quarantined": self.quarantined,
            "meta": self.meta,
        }, indent=1, sort_keys=True))

    def window(self, now: datetime, *, overlap_minutes: int, lookback_days: int) -> tuple:
        end = now - timedelta(seconds=5)
        wm = parse_iso(self.watermark) if self.watermark else None
        start = (wm - timedelta(minutes=overlap_minutes)) if wm else end - timedelta(days=lookback_days)
        return start, end

    def merge(self, messages: list, quarantined: list, *, window_start: datetime,
              window_end: datetime) -> int:
        added = 0
        for m in messages:
            if m.message_id not in self.messages:
                self.messages[m.message_id] = m
                added += 1
        for rid, reason in quarantined:
            if rid:
                self.quarantined[rid] = reason
        self.meta["quarantined_total"] = int(self.meta.get("quarantined_total", 0)) + \
            sum(1 for rid, _ in quarantined if rid)
        if len(self.quarantined) > 200:   # keep the most recent reasons only
            self.quarantined = dict(list(self.quarantined.items())[-200:])
        self.watermark = _iso(window_end)
        if self.first_read is None:
            self.first_read = _iso(window_start)
        return added

    def prune(self, now: datetime, *, retention_days: int, keep: set,
              closers: dict = None) -> int:
        """Drop messages older than retention, except open obligations (`keep`)
        and the reply that closed any parent that is still retained, so a
        closed item can never reappear open because its closer aged out first."""
        cutoff = now - timedelta(days=retention_days)
        drop = {mid for mid, m in self.messages.items()
                if mid not in keep and (parse_iso(m.sent_at) or now) < cutoff}
        for parent, closer in (closers or {}).items():
            if parent not in drop and closer in drop:
                drop.discard(closer)
        for mid in drop:
            del self.messages[mid]
        return len(drop)


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
