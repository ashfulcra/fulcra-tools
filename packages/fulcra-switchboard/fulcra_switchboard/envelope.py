"""The fulcra-workspaces/1 envelope, plus the switchboard's control line.

The envelope schema is upstream's (`additionalProperties: false`), so the
switchboard adds no fields. Its control data rides on the FIRST LINE of
`body`, which is a free string:

    verb: assign; needs: x-search; pri: P2; ref: task/<slug>.md

Verbs split in two:

* obligation verbs (`propose`, `assign`, `ask`, `blocked`, `canary`) open
  something a recipient must answer;
* terminal verbs (`accept`, `decline`, `answer`, `done`, `closed`, `joined`)
  answer or report and open nothing, so reply chains end.

A message with no control line follows the envelope `kind`: a `message`
opens an obligation, a `reply` does not, and an `ack` never opens or closes
anything.
"""
from __future__ import annotations

import hashlib
import json
import re
import uuid as _uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

PROTOCOL = "fulcra.workspaces/1"
KINDS = ("message", "reply", "ack")
OBLIGATION_VERBS = frozenset({"propose", "assign", "ask", "blocked", "canary"})
TERMINAL_VERBS = frozenset({"accept", "decline", "answer", "done", "closed", "joined"})
VERBS = OBLIGATION_VERBS | TERMINAL_VERBS

_WORKSPACE_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_SENT_AT_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2})$")
#: Names and topics are rendered into files every agent reads. Control
#: characters, backticks and markup delimiters in them could forge structure,
#: so such envelopes are quarantined rather than folded.
_UNSAFE = re.compile(r"[\x00-\x1f\x7f`<>]")
_ENVELOPE_KEYS = {"protocol", "message_id", "workspace", "sender", "recipients", "kind",
                  "sent_at", "topic", "body", "in_reply_to", "artifacts"}
_REQUIRED = ("protocol", "message_id", "workspace", "sender", "recipients", "kind",
             "sent_at", "topic", "body")


class EnvelopeError(ValueError):
    pass


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(value: str) -> Optional[datetime]:
    if not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        return None
    return dt.astimezone(timezone.utc)


def _is_uuid(value) -> bool:
    try:
        _uuid.UUID(str(value))
    except (ValueError, AttributeError, TypeError):
        return False
    return True


def validate(env: dict) -> list:
    """Return the list of schema violations (empty means valid)."""
    errors = []
    if not isinstance(env, dict):
        return ["envelope is not an object"]
    extra = set(env) - _ENVELOPE_KEYS
    if extra:
        errors.append(f"unexpected field(s): {sorted(extra)}")
    for key in _REQUIRED:
        if key not in env:
            errors.append(f"missing {key}")
    if errors:
        return errors
    if env["protocol"] != PROTOCOL:
        errors.append("protocol is not fulcra.workspaces/1")
    if not _is_uuid(env["message_id"]):
        errors.append("message_id is not a uuid")
    ws = env["workspace"]
    if not (isinstance(ws, str) and _WORKSPACE_RE.match(ws) and len(ws) <= 128):
        errors.append("workspace name is invalid")
    for key in ("sender", "topic"):
        v = env[key]
        if not (isinstance(v, str) and 1 <= len(v) <= 128):
            errors.append(f"{key} must be 1-128 characters")
    rec = env["recipients"]
    if not (isinstance(rec, list) and 1 <= len(rec) <= 128
            and all(isinstance(r, str) and 1 <= len(r) <= 128 for r in rec)
            and len(set(rec)) == len(rec)):
        errors.append("recipients must be 1-128 unique names")
    if env["kind"] not in KINDS:
        errors.append("kind must be message, reply or ack")
    if not (isinstance(env["sent_at"], str) and _SENT_AT_RE.match(env["sent_at"])):
        errors.append("sent_at must be ISO 8601 with a timezone")
    if not (isinstance(env["body"], str) and env["body"]):
        errors.append("body must be a non-empty string")
    if "in_reply_to" in env and not _is_uuid(env["in_reply_to"]):
        errors.append("in_reply_to is not a uuid")
    if "artifacts" in env:
        arts = env["artifacts"]
        if not isinstance(arts, list) or not all(
                isinstance(a, dict) and set(a) == {"path", "version"}
                and all(isinstance(a[k], str) and a[k] for k in ("path", "version"))
                for a in arts):
            errors.append("artifacts must be [{path, version}]")
    return errors


def parse_control(body: str) -> dict:
    """Parse the body's first line when it starts with `verb:`. Else {}."""
    if not isinstance(body, str):
        return {}
    first = body.split("\n", 1)[0].strip()
    if not first.lower().startswith("verb:"):
        return {}
    out: dict = {}
    for part in first.split(";"):
        if ":" not in part:
            continue
        key, value = part.split(":", 1)
        key, value = key.strip().lower(), value.strip()
        if key and value:
            out[key] = value
    verb = out.get("verb", "").lower()
    out["verb"] = verb if verb in VERBS else ""
    return out


def control_line(verb: str, **fields) -> str:
    if verb not in VERBS:
        raise EnvelopeError(f"unknown verb {verb!r}")
    parts = [f"verb: {verb}"]
    for key in ("needs", "pri", "ref", "nonce", "task"):
        value = fields.get(key)
        if value:
            if isinstance(value, (list, tuple)):
                value = ",".join(value)
            if ";" in str(value) or "\n" in str(value):
                raise EnvelopeError(f"{key} may not contain ';' or a newline")
            parts.append(f"{key}: {value}")
    return "; ".join(parts)


def build(*, workspace: str, sender: str, recipients: list, topic: str, body: str,
          kind: str = "message", in_reply_to: Optional[str] = None,
          message_id: Optional[str] = None, sent_at: Optional[str] = None,
          artifacts: Optional[list] = None) -> dict:
    env = {
        "protocol": PROTOCOL,
        "message_id": message_id or str(_uuid.uuid4()),
        "workspace": workspace,
        "sender": sender,
        "recipients": list(recipients),
        "kind": kind,
        "sent_at": sent_at or now_iso(),
        "topic": topic,
        "body": body,
    }
    if in_reply_to:
        env["in_reply_to"] = in_reply_to
    if artifacts:
        env["artifacts"] = artifacts
    errors = validate(env)
    if errors:
        raise EnvelopeError("; ".join(errors))
    return env


def note_for(env: dict) -> str:
    """The record's `note` value: a JSON STRING holding {"coord": envelope}."""
    return json.dumps({"coord": env}, separators=(",", ":"), ensure_ascii=False)


@dataclass(frozen=True)
class Message:
    """The parts of a message the fold needs. Bodies are never retained."""
    message_id: str
    sender: str
    recipients: tuple
    kind: str
    sent_at: str
    topic: str
    verb: str = ""
    needs: tuple = ()
    pri: str = ""
    ref: str = ""
    nonce: str = ""
    in_reply_to: str = ""
    record_id: str = ""
    body_sha: str = ""

    @property
    def opens(self) -> bool:
        if self.kind == "ack":
            return False
        if self.verb:
            return self.verb in OBLIGATION_VERBS
        return self.kind == "message"

    def to_dict(self) -> dict:
        d = {k: getattr(self, k) for k in self.__dataclass_fields__}
        d["recipients"] = list(self.recipients)
        d["needs"] = list(self.needs)
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Message":
        kwargs = {k: d.get(k, "") for k in cls.__dataclass_fields__}
        kwargs["recipients"] = tuple(d.get("recipients") or ())
        kwargs["needs"] = tuple(d.get("needs") or ())
        return cls(**kwargs)


@dataclass
class Parsed:
    messages: list = field(default_factory=list)
    quarantined: list = field(default_factory=list)   # (record_id, reason)
    foreign: int = 0                                  # other protocols / workspaces


def parse_rows(rows: list, workspace: str) -> Parsed:
    """Turn get-records rows into Messages. Bad notes are quarantined and counted."""
    out = Parsed()
    for row in rows:
        rid = str(row.get("id", "")) if isinstance(row, dict) else ""
        note = row.get("note") if isinstance(row, dict) else None
        if not isinstance(note, str) or not note.strip():
            out.quarantined.append((rid, "note is missing or not a string"))
            continue
        try:
            wrapper = json.loads(note)
        except ValueError:
            out.quarantined.append((rid, "note is not JSON"))
            continue
        env = wrapper.get("coord") if isinstance(wrapper, dict) else None
        if not isinstance(env, dict):
            out.foreign += 1
            continue
        if env.get("protocol") != PROTOCOL or env.get("workspace") != workspace:
            out.foreign += 1
            continue
        errors = validate(env)
        if not errors and any(_UNSAFE.search(v) for v in
                              [env["sender"], env["topic"], *env["recipients"]]):
            errors = ["sender, recipients or topic contain control or markup characters"]
        if errors:
            out.quarantined.append((rid, "; ".join(errors)))
            continue
        ctl = parse_control(env["body"])
        needs = tuple(t.strip() for t in ctl.get("needs", "").split(",") if t.strip())
        out.messages.append(Message(
            message_id=env["message_id"], sender=env["sender"],
            recipients=tuple(env["recipients"]), kind=env["kind"],
            sent_at=env["sent_at"], topic=env["topic"], verb=ctl.get("verb", ""),
            needs=needs, pri=ctl.get("pri", ""), ref=ctl.get("ref", ""),
            nonce=ctl.get("nonce", ""), in_reply_to=env.get("in_reply_to", ""),
            record_id=rid,
            body_sha=hashlib.sha256(env["body"].encode()).hexdigest()[:16]))
    return out
