"""The exit check: before an agent ends a turn, has it answered what it owes?

rc 0  current: nothing open addressed to this agent (as of the state file).
rc 1  a concrete, unhandled obligation: an open propose/assign/ask/blocked/
      canary (or plain request) addressed to this agent that it has not
      replied to in this session.
rc 3  unknown: no identity, unreadable or stale state. Never treated as clear,
      and never a reason to block a stop (that would loop and burn tokens).

An ack does not clear an item: only a reply (accept/decline/answer/done/...)
does. Replies this session already sent count as handled even before the
switchboard has read them back, which absorbs ingestion lag.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from .config import Config
from .store import atomic_write

RC_CURRENT, RC_ACTION, RC_UNKNOWN = 0, 1, 3


@dataclass
class ExitResult:
    rc: int
    reason: str = ""
    items: list = field(default_factory=list)


def sent_log_path(cfg: Config) -> Path:
    return cfg.local_dir / f"sent-{cfg.agent or 'anonymous'}.jsonl"


def record_sent(cfg: Config, env: dict) -> None:
    path = sent_log_path(cfg)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"message_id": env["message_id"], "kind": env["kind"],
                             "in_reply_to": env.get("in_reply_to", ""),
                             "sent_at": env["sent_at"]}) + "\n")


def replied_ids(cfg: Config) -> set:
    path = sent_log_path(cfg)
    out = set()
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if row.get("in_reply_to") and row.get("kind") != "ack":
            out.add(row["in_reply_to"])
    return out


def check(cfg: Config, summary, state) -> ExitResult:
    if not cfg.agent:
        return ExitResult(RC_UNKNOWN, "no agent identity configured")
    if not summary.known or state is None:
        return ExitResult(RC_UNKNOWN, summary.reason or "state unknown")
    handled = replied_ids(cfg)
    owed = [i for i in state["agents"].get(cfg.agent, {}).get("open", [])
            if i["message_id"] not in handled]
    if not owed:
        return ExitResult(RC_CURRENT)
    return ExitResult(RC_ACTION, f"{len(owed)} open item(s) addressed to {cfg.agent}", owed)


def should_block(cfg: Config, session_id: str, result: ExitResult) -> list:
    """Items not yet blocked on in this session (block at most once per item)."""
    if result.rc != RC_ACTION:
        return []
    path = cfg.local_dir / f"stop-blocked-{session_id or 'nosession'}.json"
    try:
        done = set(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        done = set()
    fresh = [i for i in result.items if i["message_id"] not in done]
    if fresh:
        atomic_write(path, json.dumps(sorted(done | {i["message_id"] for i in fresh})))
    return fresh
