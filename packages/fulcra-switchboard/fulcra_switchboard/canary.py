"""Canary: proof that an agent actually RAN after its wake, not that a wake was sent.

`send` posts `verb: canary; nonce: <random>` to the agent. A pass needs a
reply on that message (`in_reply_to`), FROM that agent, carrying the same
nonce in its control line, which the agent can only produce by reading the
channel after it woke. The latency is recorded. A wake command exiting 0
proves only that the command ran.
"""
from __future__ import annotations

import json
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

from . import envelope
from .config import Config
from .envelope import parse_iso
from .store import atomic_write


def _ledger(cfg: Config):
    return cfg.local_dir / "canaries.json"


def _load(cfg: Config) -> dict:
    try:
        return json.loads(_ledger(cfg).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def send(cfg: Config, transport, agent: str, *, sender: str) -> tuple:
    nonce = secrets.token_hex(6)
    env = envelope.build(workspace=cfg.workspace, sender=sender, recipients=[agent],
                         topic=f"bootstrap/{agent}",
                         body=envelope.control_line("canary", nonce=nonce) +
                         "\nReply on this message with `verb: answer; nonce: <the same nonce>`.")
    res = transport.record(cfg.channel, envelope.note_for(env))
    if res.state != "ok":
        return None, res.detail or "send failed"
    ledger = _load(cfg)
    ledger[env["message_id"]] = {"agent": agent, "nonce": nonce, "sent_at": env["sent_at"]}
    atomic_write(_ledger(cfg), json.dumps(ledger, indent=1, sort_keys=True))
    return env, ""


def check(cfg: Config, transport, agent: str, *, now: Optional[datetime] = None) -> dict:
    """Return {"state": PASS|PENDING|UNKNOWN|NONE, ...} for the agent's latest canary."""
    now = now or datetime.now(timezone.utc)
    ledger = {k: v for k, v in _load(cfg).items() if v.get("agent") == agent}
    if not ledger:
        return {"state": "NONE", "detail": f"no canary sent to {agent} from this host"}
    mid, entry = max(ledger.items(), key=lambda kv: kv[1]["sent_at"])
    sent = parse_iso(entry["sent_at"]) or now
    res = transport.get_records(cfg.channel,
                                (sent - timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                                (now - timedelta(seconds=5)).strftime("%Y-%m-%dT%H:%M:%SZ"))
    if not res.readable:
        return {"state": "UNKNOWN", "message_id": mid, "detail": res.detail}
    parsed = envelope.parse_rows(res.rows, cfg.workspace)
    for m in parsed.messages:
        if (m.in_reply_to == mid and m.sender == agent and m.kind != "ack"
                and m.nonce == entry["nonce"]):
            got = parse_iso(m.sent_at) or now
            return {"state": "PASS", "message_id": mid, "reply": m.message_id,
                    "latency_seconds": int((got - sent).total_seconds())}
    return {"state": "PENDING", "message_id": mid,
            "waited_seconds": int((now - sent).total_seconds())}


def announced(cfg: Config, message_id: str) -> bool:
    return bool(_load(cfg).get(message_id, {}).get("announced"))


def mark_announced(cfg: Config, message_id: str) -> None:
    ledger = _load(cfg)
    if message_id in ledger:
        ledger[message_id]["announced"] = True
        atomic_write(_ledger(cfg), json.dumps(ledger, indent=1, sort_keys=True))
