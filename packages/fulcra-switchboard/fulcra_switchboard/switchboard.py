"""One switchboard poll. The daemon is this function on a timer, no model.

    read the workspace channel over [watermark - overlap, now - 5s]
    -> merge into the local store -> fold
    -> (unless fold-only) route each open `propose` addressed to the
       switchboard, claim-before-send the `assign`/`ask`, run the wake route
    -> surface stuck work as operator asks (no accept by the deadline,
       an action whose outcome is unknown, a wake budget spent)
    -> notify the front door when the asks digest changes
    -> publish the state file (on change, and at least every heartbeat)

Pull is the correctness path; every push here is only a speedup, so a
failure in any push step is surfaced, never retried in a loop.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Optional

from . import envelope, route as routing, state as statefile
from .config import Config
from .envelope import parse_iso
from .fold import fold
from .journal import Journal
from .store import Store, atomic_write


@dataclass
class CycleReport:
    read_ok: bool = False
    read_error: str = ""
    added: int = 0
    quarantined: int = 0
    asks: int = 0
    sent: list = field(default_factory=list)
    woke: list = field(default_factory=list)
    unresolved: list = field(default_factory=list)
    notified: bool = False
    published: bool = False
    publish_error: str = ""

    def line(self) -> str:
        if not self.read_ok:
            return f"switchboard: read FAILED ({self.read_error}); state not advanced"
        return (f"switchboard: read ok, +{self.added} msg, {self.quarantined} quarantined, "
                f"{self.asks} ask(s), sent {len(self.sent)}, woke {len(self.woke)}, "
                f"unresolved {len(self.unresolved)}"
                + (", notified front door" if self.notified else "")
                + (", published" if self.published else "")
                + (f", PUBLISH FAILED ({self.publish_error})" if self.publish_error else ""))


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _uid(key: str) -> str:
    """Deterministic message_id for a switchboard action, so a resend reuses it."""
    h = hashlib.sha256(key.encode()).hexdigest()
    return f"{h[:8]}-{h[8:12]}-4{h[13:16]}-8{h[17:20]}-{h[20:32]}"


def _unresolved(key: str, topic: str, since: str, now: datetime) -> dict:
    dt = parse_iso(since) or now
    return {"id": "U" + hashlib.sha256(key.encode()).hexdigest()[:4], "message_id": key,
            "from": "switchboard", "verb": "unresolved", "topic": topic[:128], "pri": "P1",
            "acked": False, "age_hours": round((now - dt).total_seconds() / 3600.0, 1)}


def run_command(argv: list, *, stdin: str = "", env: Optional[dict] = None,
                timeout: float = 120.0) -> int:
    """Run an operator-configured wake/notify command. Returns rc (-1 = could not run)."""
    try:
        proc = subprocess.run(argv, input=stdin, text=True, capture_output=True,
                              timeout=timeout, env={**os.environ, **(env or {})})
    except (OSError, subprocess.TimeoutExpired):
        return -1
    return proc.returncode


class Switchboard:
    def __init__(self, cfg: Config, transport, *, runner=run_command):
        self.cfg = cfg
        self.t = transport
        self.runner = runner
        self.store = Store.open(cfg.local_dir / "store.json")
        self.journal = Journal(cfg.local_dir / "journal.json")
        self._claimed_this_cycle: set = set()

    # ---- routing rules (operator-owned file, re-read at most hourly) ----
    def _rules(self, now: datetime) -> tuple:
        meta = self.store.meta
        fetched = parse_iso(meta.get("routing_fetched_at", ""))
        if fetched is None or now - fetched > timedelta(hours=1):
            res = self.t.file_download(self.cfg.resolved_routing_path)
            if res.readable:
                meta["routing_text"] = res.text
                meta["routing_fetched_at"] = _iso(now)
                meta.pop("routing_error", None)
            else:
                meta["routing_error"] = res.detail or "routing.md unreadable"
        if "routing_text" not in meta:
            return None, meta.get("routing_error", "routing.md never read")
        rules, errors = routing.parse(meta["routing_text"])
        return rules, "; ".join(errors)

    # ---- outward actions -------------------------------------------------
    def _send(self, key: str, env: dict, report: CycleReport, now: datetime) -> bool:
        """Claim, then send. True only when the send itself succeeded."""
        if not self.journal.claim(key, message_id=env["message_id"], envelope=env,
                                  claimed_at=_iso(now), resends=0, waited=0):
            return False
        self._claimed_this_cycle.add(key)
        res = self.t.record(self.cfg.channel, envelope.note_for(env))
        ok = res.state == "ok"
        self.journal.mark(key, "sent" if ok else "send-failed", detail=res.detail)
        report.sent.append(env["message_id"])
        return ok

    def _check_sends(self, now: datetime) -> None:
        """Advance read-back for sent messages; one same-id resend, never more."""
        cycles = int(self.cfg.setting("readback_cycles"))
        for key, entry in list(self.journal.entries.items()):
            if not key.startswith("route:") or \
                    entry.get("state") not in ("claimed", "sent", "resent", "send-failed"):
                continue
            if entry.get("message_id") in self.store.messages:
                self.journal.mark(key, "observed")   # also heals a crash after claim
                continue
            if entry.get("state") == "claimed":
                continue   # outcome unknown: surfaced, never resent blindly
            waited = int(entry.get("waited", 0)) + 1
            self.journal.mark(key, entry["state"], waited=waited)
            if waited >= cycles and int(entry.get("resends", 0)) == 0:
                res = self.t.record(self.cfg.channel, envelope.note_for(entry["envelope"]))
                self.journal.mark(key, "resent" if res.state == "ok" else "send-failed",
                                  resends=1, waited=0, detail=res.detail)

    def journal_unresolved(self, now: datetime) -> list:
        """Every action whose outcome is unknown or failed, re-derived each cycle
        until the operator resolves it (`fulcra-switchboard resolve <key>`).
        Front-door notify failures are reported once in the state's coverage,
        not as asks: an ask would change the digest and re-trigger the notify."""
        cycles = int(self.cfg.setting("readback_cycles"))
        out = []
        for key, e in sorted(self.journal.entries.items()):
            state, since = e.get("state"), e.get("claimed_at", "")
            if state in ("observed", "ran", "resolved") or key.startswith(("notify:", "deadline:")):
                continue
            if state == "claimed" and key not in self._claimed_this_cycle:
                topic = f"outcome unknown (crash between claim and result): {key}"
            elif state in ("failed", "skipped"):
                topic = e.get("reason") or f"{key} failed (rc {e.get('rc')})"
            elif state in ("sent", "resent", "send-failed") and int(e.get("resends", 0)) >= 1 \
                    and int(e.get("waited", 0)) >= cycles:
                topic = f"message {e.get('message_id')} never became readable"
            else:
                continue
            out.append(_unresolved(key, topic, since, now))
        return out

    def _wake(self, agent: str, assign_mid: str, topic: str, now: datetime,
              report: CycleReport) -> None:
        info = self.cfg.agents.get(agent, {})
        route_name = info.get("wake")
        if not route_name:
            return  # mailbox-only: the agent reads the channel on its own schedule
        spec = self.cfg.wake_routes.get(route_name)
        key = f"wake:{assign_mid}:{agent}"
        if not spec or not spec.get("argv"):
            if self.journal.claim(key, agent=agent, claimed_at=_iso(now)):
                self.journal.mark(key, "skipped",
                                  reason=f"wake route {route_name!r} for {agent} is not configured")
            return
        today = now.strftime("%Y-%m-%d")
        spent = sum(1 for k, e in self.journal.entries.items()
                    if k.startswith("wake:") and e.get("agent") == agent and e.get("day") == today
                    and e.get("state") != "skipped")
        if spent >= int(self.cfg.setting("daily_wake_budget")):
            if self.journal.claim(key, agent=agent, claimed_at=_iso(now)):
                self.journal.mark(key, "skipped", reason=f"daily wake budget for {agent} is spent")
            return
        if not self.journal.claim(key, agent=agent, day=today, claimed_at=_iso(now)):
            return
        self._claimed_this_cycle.add(key)
        rc = self.runner(spec["argv"], env={
            "SWITCHBOARD_AGENT": agent, "SWITCHBOARD_MESSAGE_ID": assign_mid,
            "SWITCHBOARD_TOPIC": topic, "SWITCHBOARD_WORKSPACE": self.cfg.workspace})
        self.journal.mark(key, "ran" if rc == 0 else "failed", rc=rc,
                          reason=None if rc == 0 else f"wake route {route_name!r} for {agent} exited {rc}")
        report.woke.append(agent)

    def _route_proposals(self, result, now: datetime, report: CycleReport) -> None:
        cfg = self.cfg
        proposals = [i for i in result.open_for(cfg.switchboard)
                     if i.message.verb == "propose"]
        if not proposals:
            return
        rules, err = self._rules(now)
        for item in proposals:
            m = item.message
            key = f"route:{m.message_id}"
            entry = self.journal.get(key)
            if entry.get("state") == "resolved" and entry.get("message_id") not in self.store.messages:
                # The operator resolved an action that never landed: route it again.
                self.journal.forget(key)
            elif entry:
                continue
            chosen = routing.route(m.needs, rules or [])
            if chosen and chosen.target != "operator":
                target = chosen.target
                recipients = [target]
                sponsor = cfg.agents.get(target, {}).get("sponsor")
                if sponsor and sponsor != target:
                    recipients.append(sponsor)
                body = envelope.control_line("assign", needs=list(m.needs), pri=m.pri, ref=m.ref) + \
                    f"\nRouted from {m.sender} by routing rule on line {chosen.rule.line}. " \
                    "Reply with `verb: accept` (or decline) on this thread."
                env = envelope.build(workspace=cfg.workspace, sender=cfg.switchboard,
                                     recipients=recipients, topic=m.topic, body=body,
                                     kind="reply", in_reply_to=m.message_id,
                                     message_id=_uid(key), sent_at=_iso(now))
                if self._send(key, env, report, now):
                    for agent in recipients:
                        self._wake(agent, env["message_id"], m.topic, now, report)
            else:
                why = (f"rules unreadable ({err})" if rules is None else
                       f"no rule covers needs {list(m.needs) or '(none given)'}")
                body = envelope.control_line("ask", pri=m.pri or "P2", ref=m.ref) + \
                    f"\nWork proposed by {m.sender} could not be routed: {why}. Who should take it?"
                env = envelope.build(workspace=cfg.workspace, sender=cfg.switchboard,
                                     recipients=[cfg.front_door], topic=m.topic, body=body,
                                     kind="reply", in_reply_to=m.message_id,
                                     message_id=_uid(key), sent_at=_iso(now))
                self._send(key, env, report, now)

    def _deadlines(self, result, now: datetime, report: CycleReport) -> None:
        limit = timedelta(minutes=int(self.cfg.setting("accept_minutes")))
        for item in result.items.values():
            m = item.message
            if not item.open or m.verb != "assign" or m.sender != self.cfg.switchboard:
                continue
            key = f"deadline:{m.message_id}"
            if self.journal.get(key).get("state") == "resolved":
                continue
            sent = parse_iso(m.sent_at)
            if sent and now - sent > limit:
                report.unresolved.append(_unresolved(
                    key, f"{', '.join(m.recipients)} has not accepted {m.topic}", m.sent_at, now))

    def _notify(self, st: dict, now: datetime, report: CycleReport) -> None:
        """Run the front-door notify once per digest version. A failure is
        recorded once (coverage.notify_error) and is not retried for that
        version, so a broken notify command cannot loop."""
        meta = self.store.meta
        version = st["digest_version"]
        if not st["asks"] or version == meta.get("notified_version"):
            return
        argv = (self.cfg.notify or {}).get("argv")
        if not argv:
            return
        today = now.strftime("%Y-%m-%d")
        if meta.get("notify_day") != today:
            meta["notify_day"], meta["notify_count"] = today, 0
        urgent = any(a.get("pri") == "P1" for a in st["asks"])
        if not urgent and int(meta.get("notify_count", 0)) >= int(self.cfg.setting("daily_notify_cap")):
            return
        key = f"notify:{version}"
        if not self.journal.claim(key, claimed_at=_iso(now)):
            return
        self._claimed_this_cycle.add(key)
        digest = json.dumps({"digest_version": version, "asks": st["asks"],
                             "coverage": st["coverage"]}, sort_keys=True)
        rc = self.runner(argv, stdin=digest, env={"SWITCHBOARD_DIGEST_VERSION": version})
        self.journal.mark(key, "ran" if rc == 0 else "failed", rc=rc)
        meta["notify_count"] = int(meta.get("notify_count", 0)) + 1
        if rc == 0:
            meta["notified_version"] = version
            meta.pop("notify_error", None)
            report.notified = True
        else:
            meta["notify_error"] = f"front-door notify exited {rc} at {_iso(now)}"

    # ---- the cycle ------------------------------------------------------
    def cycle(self, now: Optional[datetime] = None, *, fold_only: bool = False) -> CycleReport:
        now = now or datetime.now(timezone.utc)
        cfg, report = self.cfg, CycleReport()
        self.journal.reload()   # pick up `resolve` from another process
        start, end = self.store.window(now, overlap_minutes=int(cfg.setting("overlap_minutes")),
                                       lookback_days=int(cfg.setting("bootstrap_lookback_days")))
        res = self.t.get_records(cfg.channel, _iso(start), _iso(end))
        if res.readable:
            parsed = envelope.parse_rows(res.rows, cfg.workspace)
            report.added = self.store.merge(parsed.messages, parsed.quarantined,
                                            window_start=start, window_end=end)
            self.store.meta["checked_at"] = _iso(now)
            report.read_ok = True
        else:
            report.read_error = res.detail or "channel read failed"
        report.quarantined = len(self.store.quarantined)

        result = fold(list(self.store.messages.values()), front_door=cfg.front_door)
        self._claimed_this_cycle = set()
        if report.read_ok and not fold_only:
            self._route_proposals(result, now, report)
            self._check_sends(now)
            self._deadlines(result, now, report)
        report.unresolved.extend(self.journal_unresolved(now))
        st = statefile.build(
            result, workspace=cfg.workspace, front_door=cfg.front_door,
            checked_at=self.store.meta.get("checked_at", ""), now=now,
            first_read=self.store.first_read, quarantined=report.quarantined,
            expected_agents=cfg.expected_agents, read_error=report.read_error,
            unresolved=report.unresolved, rules=self._rules(now)[0] or [],
            notify_error=self.store.meta.get("notify_error", ""))
        report.asks = len(st["asks"])
        if report.read_ok:
            self._notify(st, now, report)
            st["coverage"]["notify_error"] = self.store.meta.get("notify_error", "")

        last = parse_iso(self.store.meta.get("published_at", ""))
        heartbeat = timedelta(minutes=int(cfg.setting("heartbeat_minutes")))
        content = statefile.content_version(st)
        due = (last is None or now - last >= heartbeat
               or content != self.store.meta.get("published_content"))
        text = statefile.render(st)
        atomic_write(cfg.local_dir / "state.md", text)
        if due:
            pub = self.t.file_upload(cfg.resolved_state_path, text)
            if pub.state == "ok":
                self.store.meta["published_at"] = _iso(now)
                self.store.meta["published_content"] = content
                report.published = True
            else:
                report.publish_error = pub.detail or "upload failed"
        keep = {i.message.message_id for i in result.items.values() if i.open}
        self.store.prune(now, retention_days=int(cfg.setting("retention_days")), keep=keep,
                         closers={i.message.message_id: i.closed_by
                                  for i in result.items.values() if i.closed_by})
        self.journal.prune(now, retention_days=int(cfg.setting("retention_days")))
        self.store.save()
        return report
