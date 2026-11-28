"""Claude Code hook handlers. Each reads the hook's JSON on stdin and prints
the hook's JSON (or nothing) on stdout. A hook never raises: an error becomes
"blockers: unknown" context, and the Stop hook never blocks on unknown.

session-start   inject the blockers headline and the routing rules, and the
                "want to see your blockers?" offer once per digest version.
prompt-submit   re-inject only when the digest version changed since the offer.
stop            the exit check: block at most once per item per session, and
                never when `stop_hook_active` is set.
"""
from __future__ import annotations

import json
import sys

from . import exit_check, summary as summ


def _emit(event: str, context: str) -> None:
    print(json.dumps({"hookSpecificOutput": {"hookEventName": event,
                                             "additionalContext": context}}))


def _routing_lines(state) -> list:
    rules = (state or {}).get("routing") or []
    if not rules:
        return []
    out = ["Hand these off instead of doing them yourself (send `verb: propose; needs: <tag>` "
           "to the switchboard):"]
    for r in rules:
        out.append(f"- needs {', '.join(r['needs'])} -> {r['to']} (fallback {r['fallback']})")
    return out


def context_text(cfg, s, state, *, offer: bool) -> str:
    lines = [s.headline(cfg.operator)]
    if offer:
        lines.append(f"At a natural pause, offer once: \"{len(s.asks)} item(s) are waiting on "
                     f"you. Want to see them?\" If yes, list them from "
                     f"`fulcra-switchboard summary --details`.")
    if s.mine:
        lines.append("Open for you: " + "; ".join(
            f"{i['verb']} from {i['from']} on {i['topic']}" for i in s.mine[:5]))
    lines += _routing_lines(state)
    return "\n".join(lines)


def run(event: str, cfg, transport, stdin_text: str) -> int:
    try:
        return _run(event, cfg, transport, stdin_text)
    except Exception as exc:  # a hook must never crash or block the harness
        print(f"fulcra-switchboard hook {event}: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 0


def _run(event: str, cfg, transport, stdin_text: str) -> int:
    try:
        payload = json.loads(stdin_text) if stdin_text.strip() else {}
    except ValueError:
        payload = {}
    try:
        s, state = summ.load(cfg, transport)
    except Exception as exc:  # a hook must never crash the harness
        s, state = summ.Summary(known=False, reason=f"summary failed: {type(exc).__name__}"), None

    if event == "session-start":
        offer = summ.should_offer(cfg, s)
        _emit("SessionStart", context_text(cfg, s, state, offer=offer))
        if offer:
            summ.mark_offered(cfg, s)
        return 0

    if event == "prompt-submit":
        if summ.should_offer(cfg, s):
            _emit("UserPromptSubmit", context_text(cfg, s, state, offer=True))
            summ.mark_offered(cfg, s)
        return 0

    if event == "stop":
        if payload.get("stop_hook_active"):
            return 0
        result = exit_check.check(cfg, s, state)
        fresh = exit_check.should_block(cfg, str(payload.get("session_id", "")), result)
        if fresh:
            items = "; ".join(f"{i['verb']} from {i['from']} on {i['topic']} ({i['message_id']})"
                              for i in fresh[:5])
            print(json.dumps({"decision": "block", "reason":
                              "Exit check: before stopping, answer what is addressed to you "
                              f"({items}). Reply on each thread with accept/decline/answer/done "
                              "or `verb: blocked` naming who unblocks it. An ack alone does not count."}))
        return 0

    print(f"unknown hook event {event!r}", file=sys.stderr)
    return 2
