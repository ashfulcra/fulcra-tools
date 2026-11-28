"""The published state file: one OKF Markdown file the switchboard owns.

It lives at `workspace/<ws>/role/<switchboard-role>/progress.md` (the role's
progress file, which upstream gives to the role holder). It carries ids,
senders, topics, ages and counts, never message bodies, so peer or agent text
cannot ride into every agent's context through it.

`checked_at` is the time of the last SUCCESSFUL channel read. It is rewritten
at least every `heartbeat_minutes` even when nothing changed, so a reader can
tell a dead switchboard (stale `checked_at`) from a quiet fleet.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from typing import Optional

from .envelope import parse_iso
from .fold import FoldResult, digest_version, stable_ask_ids

SCHEMA = "fulcra-switchboard/state-1"
_JSON_BLOCK = re.compile(r"```json\n(.*?)\n```", re.S)


def _age_hours(sent_at: str, now: datetime) -> float:
    dt = parse_iso(sent_at)
    return round(((now - dt).total_seconds() / 3600.0), 1) if dt else -1.0


def build(result: FoldResult, *, workspace: str, front_door: str, checked_at: str,
          now: datetime, first_read: Optional[str], quarantined: int,
          expected_agents: list, read_error: str = "", unresolved: list = (),
          rules: list = (), notify_error: str = "") -> dict:
    ids = stable_ask_ids([i.message.message_id for i in result.asks])
    asks = []
    for item in sorted(result.asks, key=lambda i: i.message.sent_at):
        m = item.message
        asks.append({"id": ids[m.message_id], "message_id": m.message_id, "from": m.sender,
                     "verb": m.verb or m.kind, "topic": m.topic, "pri": m.pri,
                     "acked": item.acked, "age_hours": _age_hours(m.sent_at, now)})
    for parent, reply in result.conflicts:
        asks.append({"id": "C" + hashlib.sha256(reply.encode()).hexdigest()[:6], "message_id": reply,
                     "from": "switchboard", "verb": "conflict", "topic": f"conflicting answer to {parent}",
                     "pri": "P1", "acked": False, "age_hours": 0.0})
    for u in unresolved:
        asks.append(u)
    agents = {}
    for agent, items in sorted(result.open_by_agent.items()):
        agents[agent] = {
            "open": [{"message_id": i.message.message_id, "from": i.message.sender,
                      "verb": i.message.verb or i.message.kind, "topic": i.message.topic,
                      "acked": i.acked, "age_hours": _age_hours(i.message.sent_at, now)}
                     for i in sorted(items, key=lambda i: i.message.sent_at)],
            "blocked": sum(1 for i in items if i.message.verb == "blocked"),
        }
    missing = sorted(set(expected_agents) - result.joined)
    version = digest_version(result)
    if unresolved:
        version += "-" + hashlib.sha256("\n".join(sorted(u["message_id"] for u in unresolved))
                                         .encode()).hexdigest()[:6]
    return {
        "schema": SCHEMA,
        "workspace": workspace,
        "front_door": front_door,
        "checked_at": checked_at,
        "generated_at": now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "digest_version": version,
        "read_error": read_error,
        "coverage": {"history_from": first_read, "quarantined": quarantined,
                     "orphan_replies": result.orphan_replies,
                     "not_bootstrapped": missing, "notify_error": notify_error},
        "asks": asks,
        "agents": agents,
        "routing": [{"needs": sorted(r.tags), "to": r.target, "fallback": r.fallback}
                    for r in rules],
    }


def render(state: dict) -> str:
    """JSON block first (the authority for tools), then a human summary.
    Names and topics are already free of control and markup characters
    (envelope.parse_rows quarantines any that are not)."""
    asks = state["asks"]
    lines = [
        "---",
        "type: SwitchboardState",
        f"workspace: {state['workspace']}",
        f"checked_at: {state['checked_at']}",
        f"digest_version: {state['digest_version']}",
        "---",
        "",
        "# Switchboard state",
        "",
        "Machine-readable copy (the authority for tools):",
        "",
        "```json", json.dumps(state, indent=1, sort_keys=True), "```",
        "",
        f"Last successful channel read: {state['checked_at']}.",
        f"Waiting on the operator (via {state['front_door']}): {len(asks)}.",
    ]
    for a in asks:
        lines.append(f"- {a['id']} {a['verb']} from {a['from']}: {a['topic']} ({a['age_hours']}h)")
    cov = state["coverage"]
    if cov["not_bootstrapped"]:
        lines.append(f"Not yet on the switchboard: {', '.join(cov['not_bootstrapped'])}.")
    if state.get("read_error"):
        lines.append(f"Last read failed: {state['read_error']}")
    if cov.get("notify_error"):
        lines.append(f"Front-door notify failing: {cov['notify_error']}")
    lines.append("")
    return "\n".join(lines)


def content_version(state: dict) -> str:
    """Hash of everything a reader acts on, minus clocks and ages, so any
    change (not only a change in operator asks) triggers a publish."""
    def strip(v):
        if isinstance(v, dict):
            return {k: strip(x) for k, x in v.items()
                    if k not in ("age_hours", "generated_at", "checked_at")}
        if isinstance(v, list):
            return [strip(x) for x in v]
        return v
    return hashlib.sha256(json.dumps(strip(state), sort_keys=True).encode()).hexdigest()[:16]


class StateError(ValueError):
    pass


def parse(text: str) -> dict:
    match = _JSON_BLOCK.search(text or "")
    if not match:
        raise StateError("state file has no JSON block")
    try:
        state = json.loads(match.group(1))
    except ValueError as exc:
        raise StateError(f"state JSON is malformed: {exc}") from exc
    if not isinstance(state, dict) or state.get("schema") != SCHEMA:
        raise StateError("state file has an unknown schema")
    for key in ("checked_at", "digest_version", "asks", "agents", "coverage"):
        if key not in state:
            raise StateError(f"state file is missing {key}")
    return state


def staleness(state: dict, now: datetime, stale_minutes: int) -> Optional[str]:
    """None when fresh, else the reason the state cannot be trusted."""
    checked = parse_iso(state.get("checked_at") or "")
    if checked is None:
        return "no successful read recorded"
    age = (now - checked).total_seconds() / 60.0
    if age < -5:
        return "checked_at is in the future (clock skew or a forged file)"
    if age > stale_minutes:
        return f"last successful read {int(age)} min ago (switchboard down or blind)"
    return None
