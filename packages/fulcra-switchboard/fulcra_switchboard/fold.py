"""Fold a workspace channel into open obligations and operator asks.

A pure function of the messages it is given. Rules:

* An obligation is a message that `opens` (see envelope.Message).
* It CLOSES when a non-ack message replies to it (`in_reply_to`) and that
  reply's sender is one of the obligation's recipients. A reply from anyone
  else, or an ack, closes nothing. That rule is what makes a forged answer
  harmless: only the agent an ask was addressed to can answer it.
* An ack is recorded (`acked`) but the obligation stays open.
* The first closer wins. A later decision (answer/accept/decline) with a
  different body, from a recipient of an already-answered ASK, is a conflict
  and is surfaced as its own ask until a recipient replies `closed` on it.
* Operator asks are open obligations addressed to the front-door agent.
  Each ask's id is derived from its message_id, so it survives restarts.

Request != receipt != reply (concept ported from
packages/coord-mesh/coord_mesh/attention.py).
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

from .envelope import Message, parse_iso

#: Replies that decide something. Two different decisions on one ask conflict;
#: a decision followed by `done` or `closed` does not.
DECISION_VERBS = frozenset({"answer", "accept", "decline", "reply"})


@dataclass
class Item:
    message: Message
    acked: bool = False
    closed_by: Optional[str] = None          # message_id of the closing reply
    closed_verb: str = ""
    closer_sha: str = ""

    @property
    def open(self) -> bool:
        return self.closed_by is None


@dataclass
class FoldResult:
    items: dict = field(default_factory=dict)          # message_id -> Item
    asks: list = field(default_factory=list)           # open Items addressed to front door
    conflicts: list = field(default_factory=list)      # (ask message_id, conflicting reply id)
    open_by_agent: dict = field(default_factory=dict)  # agent -> [Item]
    joined: set = field(default_factory=set)
    orphan_replies: int = 0                            # replies whose parent we never read

    def open_for(self, agent: str) -> list:
        return list(self.open_by_agent.get(agent, []))


_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


def _sort_key(m: Message):
    return (parse_iso(m.sent_at) or _EPOCH, m.message_id)


def ask_id(message_id: str, length: int = 4) -> str:
    return "A" + hashlib.sha256(message_id.encode()).hexdigest()[:length]


def stable_ask_ids(message_ids: list) -> dict:
    """Short ids, lengthened only where two open asks would collide."""
    out: dict = {}
    length = 4
    while True:
        out = {mid: ask_id(mid, length) for mid in message_ids}
        if len(set(out.values())) == len(out) or length >= 16:
            return out
        length += 2


def fold(messages: list, *, front_door: str) -> FoldResult:
    result = FoldResult()
    ordered = sorted({m.message_id: m for m in messages}.values(), key=_sort_key)
    for m in ordered:
        if m.verb == "joined":
            result.joined.add(m.sender)
        if m.opens:
            result.items[m.message_id] = Item(message=m)
    seen_ids = {x.message_id for x in ordered}
    conflicts: dict = {}
    for m in ordered:
        if not m.in_reply_to:
            continue
        parent = result.items.get(m.in_reply_to)
        if parent is None:
            if m.in_reply_to not in seen_ids:
                result.orphan_replies += 1
            continue
        if m.sender not in parent.message.recipients:
            continue
        if m.kind == "ack":
            parent.acked = True
            continue
        verb = m.verb or m.kind
        if parent.closed_by is None:
            parent.closed_by = m.message_id
            parent.closed_verb = verb
            parent.closer_sha = m.body_sha
            continue
        if verb == "closed":
            # A recipient explicitly settles the thread: any conflict is cleared.
            conflicts.pop(parent.message.message_id, None)
            continue
        if (front_door in parent.message.recipients and verb in DECISION_VERBS
                and parent.closed_verb in DECISION_VERBS and m.body_sha != parent.closer_sha):
            conflicts[parent.message.message_id] = m.message_id
    result.conflicts = sorted(conflicts.items())
    for item in result.items.values():
        if not item.open:
            continue
        for agent in item.message.recipients:
            result.open_by_agent.setdefault(agent, []).append(item)
        if front_door in item.message.recipients:
            result.asks.append(item)
    return result


def digest_version(result: FoldResult) -> str:
    keys = sorted(i.message.message_id for i in result.asks)
    keys += sorted(f"conflict:{a}:{b}" for a, b in result.conflicts)
    return hashlib.sha256("\n".join(keys).encode()).hexdigest()[:12]
