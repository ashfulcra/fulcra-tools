"""What any agent shows: "N things are waiting on you" — or that it can't tell.

Reads the published state file (one store download), caches the answer for a
minute, and never prints a clean zero it did not measure: a failed read, an
unparseable file or a stale `checked_at` all render as `blockers: unknown`.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from . import state as statefile
from .config import Config
from .store import atomic_write

CACHE_SECONDS = 60


@dataclass
class Summary:
    known: bool
    reason: str = ""
    asks: list = field(default_factory=list)
    mine: list = field(default_factory=list)
    digest_version: str = ""
    not_bootstrapped: list = field(default_factory=list)
    checked_at: str = ""
    notes: list = field(default_factory=list)

    def headline(self, operator: str) -> str:
        if not self.known:
            return f"blockers: unknown ({self.reason})"
        oldest = max((a.get("age_hours", 0) for a in self.asks), default=0)
        parts = [f"{len(self.asks)} waiting on {operator}"
                 + (f" (oldest {_age(oldest)})" if self.asks else "")]
        if self.mine is not None:
            parts.append(f"{len(self.mine)} open for you")
        text = "blockers: " + ", ".join(parts)
        if self.notes:
            text += " [" + "; ".join(self.notes) + "]"
        return text

    def detail_lines(self) -> list:
        lines = [f"- {a['id']} {a['verb']} from {a['from']}: {a['topic']} ({_age(a['age_hours'])})"
                 for a in self.asks]
        for note in self.notes:
            lines.append(f"note: {note}")
        if self.not_bootstrapped:
            lines.append("not yet on the switchboard (their work is not counted): "
                         + ", ".join(self.not_bootstrapped))
        return lines

    def to_dict(self) -> dict:
        return {"known": self.known, "reason": self.reason, "asks": self.asks,
                "mine": self.mine, "digest_version": self.digest_version,
                "not_bootstrapped": self.not_bootstrapped, "checked_at": self.checked_at,
                "notes": self.notes}


def _age(hours: float) -> str:
    if hours < 0:
        return "age unknown"
    return f"{hours / 24:.1f}d" if hours >= 24 else f"{hours:.0f}h"


def _cache_path(cfg: Config) -> Path:
    return cfg.local_dir / "summary-cache.json"


def from_state(st: dict, cfg: Config, now: datetime) -> Summary:
    stale = statefile.staleness(st, now, int(cfg.setting("stale_minutes")))
    if stale:
        return Summary(known=False, reason=stale, checked_at=st.get("checked_at", ""))
    mine = None
    if cfg.agent:
        mine = st["agents"].get(cfg.agent, {}).get("open", [])
    cov = st["coverage"]
    notes = []
    if st.get("read_error"):
        notes.append(f"latest read failed: {st['read_error']}")
    if cov.get("notify_error"):
        notes.append(f"front-door notify failing: {cov['notify_error']}")
    if cov.get("quarantined"):
        notes.append(f"{cov['quarantined']} malformed message(s) quarantined")
    if cov.get("not_bootstrapped"):
        notes.append(f"{len(cov['not_bootstrapped'])} agent(s) not on the switchboard yet")
    return Summary(known=True, asks=list(st["asks"]), mine=mine,
                   digest_version=st["digest_version"],
                   not_bootstrapped=list(cov.get("not_bootstrapped", [])),
                   checked_at=st["checked_at"], notes=notes)


def load(cfg: Config, transport, *, now: Optional[datetime] = None,
         use_cache: bool = True) -> tuple:
    """Return (Summary, state-or-None). Caches both success and failure for a minute."""
    now = now or datetime.now(timezone.utc)
    cache = _cache_path(cfg)
    text = None
    if use_cache and cache.exists():
        try:
            cached = json.loads(cache.read_text(encoding="utf-8"))
            if time.time() - float(cached.get("at", 0)) < CACHE_SECONDS:
                text = cached.get("text")
                if text is None:
                    return Summary(known=False, reason=cached.get("reason", "cached failure")), None
        except (OSError, ValueError):
            text = None
    if text is None:
        res = transport.file_download(cfg.resolved_state_path)
        if not res.readable or not res.text:
            reason = f"state file unreadable: {res.detail or 'empty'}"
            _write_cache(cache, None, reason)
            return Summary(known=False, reason=reason), None
        text = res.text
        _write_cache(cache, text, "")
    try:
        st = statefile.parse(text)
    except statefile.StateError as exc:
        return Summary(known=False, reason=str(exc)), None
    return from_state(st, cfg, now), st


def _write_cache(path: Path, text: Optional[str], reason: str) -> None:
    try:
        atomic_write(path, json.dumps({"at": time.time(), "text": text, "reason": reason}))
    except OSError:
        pass


def should_offer(cfg: Config, summary: Summary) -> bool:
    """Offer "want to see your blockers?" once per digest version, per agent identity."""
    if not summary.known or not summary.asks:
        return False
    path = cfg.local_dir / f"offered-{cfg.agent or 'anonymous'}.json"
    try:
        seen = json.loads(path.read_text(encoding="utf-8")).get("digest_version")
    except (OSError, ValueError):
        seen = None
    return seen != summary.digest_version


def mark_offered(cfg: Config, summary: Summary) -> None:
    path = cfg.local_dir / f"offered-{cfg.agent or 'anonymous'}.json"
    atomic_write(path, json.dumps({"digest_version": summary.digest_version}))
