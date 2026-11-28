"""`fulcra-switchboard` command line.

Exit codes: 0 ok / current, 1 action needed (exit-check) or a refused send,
2 usage or config error, 3 unknown (a read that proved nothing).
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone

from . import (__version__, bootstrap, canary, config as config_mod, envelope,
               exit_check, hooks, route as routing, summary as summ)
from .journal import Journal
from .switchboard import Switchboard
from .transport import CliTransport

RC_OK, RC_ACTION, RC_USAGE, RC_UNKNOWN = 0, 1, 2, 3


def _transport(args):
    return CliTransport(timeout=args.timeout)


def cmd_run(cfg, args) -> int:
    sb = Switchboard(cfg, _transport(args))
    while True:
        report = sb.cycle(fold_only=args.fold_only)
        print(f"{datetime.now(timezone.utc):%Y-%m-%dT%H:%M:%SZ} {report.line()}", flush=True)
        if args.once:
            return RC_OK if report.read_ok and not report.publish_error else RC_UNKNOWN
        time.sleep(int(cfg.setting("poll_seconds")))


def cmd_summary(cfg, args) -> int:
    s, _ = summ.load(cfg, _transport(args), use_cache=not args.no_cache)
    if args.json:
        print(json.dumps(s.to_dict(), separators=(",", ":")))
    else:
        print(s.headline(cfg.operator))
        if args.details:
            for line in s.detail_lines():
                print(line)
    print(f"summary: known={s.known}", file=sys.stderr)
    return RC_OK if s.known else RC_UNKNOWN


def cmd_exit_check(cfg, args) -> int:
    s, st = summ.load(cfg, _transport(args), use_cache=not args.no_cache)
    result = exit_check.check(cfg, s, st)
    if args.json:
        print(json.dumps({"rc": result.rc, "reason": result.reason, "items": result.items},
                         separators=(",", ":")))
    else:
        label = {0: "current", 1: "ACTION NEEDED", 3: "unknown"}[result.rc]
        print(f"exit-check: {label}" + (f": {result.reason}" if result.reason else ""))
        for i in result.items:
            print(f"- {i['verb']} from {i['from']} on {i['topic']} ({i['message_id']})")
    return result.rc


def _topic_for_reply(cfg, args, transport) -> str:
    if args.topic:
        return args.topic
    _, st = summ.load(cfg, transport)
    for item in ((st or {}).get("agents", {}).get(cfg.agent, {}).get("open", [])):
        if item["message_id"] == args.reply_to:
            return item["topic"]
    raise config_mod.ConfigError("--topic is required (the parent is not in your open list)")


def cmd_send(cfg, args) -> int:
    if not cfg.agent:
        print("send: no agent identity (set FULCRA_SWITCHBOARD_AGENT)", file=sys.stderr)
        return RC_USAGE
    t = _transport(args)
    try:
        topic = _topic_for_reply(cfg, args, t) if args.reply_to else args.topic
        if not topic:
            raise config_mod.ConfigError("--topic is required for a new message")
        if args.ack:
            if not args.reply_to:
                raise config_mod.ConfigError("--ack needs --reply-to")
            body, kind = args.text or "received", "ack"
        elif not args.verb:
            raise config_mod.ConfigError("--verb is required (or --ack)")
        else:
            body = envelope.control_line(args.verb, needs=args.needs, pri=args.pri,
                                         ref=args.ref, nonce=args.nonce)
            if args.text:
                body += "\n" + args.text
            kind = "reply" if args.reply_to else "message"
        recipients = [r.strip() for r in (args.to or "").split(",") if r.strip()]
        if not recipients:
            raise config_mod.ConfigError("--to is required")
        env = envelope.build(workspace=cfg.workspace, sender=cfg.agent, recipients=recipients,
                             topic=topic, body=body, kind=kind,
                             in_reply_to=args.reply_to or None)
    except (config_mod.ConfigError, envelope.EnvelopeError) as exc:
        print(f"send: {exc}", file=sys.stderr)
        return RC_USAGE
    res = t.record(cfg.channel, envelope.note_for(env))
    if res.state != "ok":
        print(f"send: NOT SENT ({res.detail})", file=sys.stderr)
        return RC_ACTION
    exit_check.record_sent(cfg, env)
    print(f"sent {env['message_id']} (accepted for ingestion; not yet read back)")
    return RC_OK


def cmd_hook(cfg, args) -> int:
    return hooks.run(args.event, cfg, _transport(args), sys.stdin.read())


def cmd_install_hooks(cfg, args) -> int:
    cmd = "fulcra-switchboard"
    settings = {"hooks": {
        "SessionStart": [{"hooks": [{"type": "command", "command": f"{cmd} hook session-start",
                                     "timeout": 15}]}],
        "UserPromptSubmit": [{"hooks": [{"type": "command", "command": f"{cmd} hook prompt-submit",
                                         "timeout": 10}]}],
        "Stop": [{"hooks": [{"type": "command", "command": f"{cmd} hook stop", "timeout": 15}]}],
    }}
    print(json.dumps(settings, indent=2))
    print("Review, then merge these into .claude/settings.json yourself. Nothing was written.",
          file=sys.stderr)
    return RC_OK


def cmd_bootstrap(cfg, args) -> int:
    try:
        print(bootstrap.render(cfg, args.agent, args.variant, args.sponsor or ""))
    except bootstrap.BootstrapError as exc:
        print(f"bootstrap: {exc}", file=sys.stderr)
        return RC_USAGE
    return RC_OK


def cmd_canary(cfg, args) -> int:
    t = _transport(args)
    if args.action == "send":
        env, err = canary.send(cfg, t, args.agent, sender=cfg.agent or cfg.switchboard)
        if env is None:
            print(f"canary: NOT SENT ({err})", file=sys.stderr)
            return RC_ACTION
        print(f"canary {env['message_id']} sent to {args.agent}; now wake it the way its route says")
        return RC_OK
    result = canary.check(cfg, t, args.agent)
    print(json.dumps(result, separators=(",", ":")))
    if result["state"] == "PASS" and args.notify and canary.announced(cfg, result["message_id"]):
        print("canary: pass already announced", file=sys.stderr)
    elif result["state"] == "PASS" and args.notify:
        env = envelope.build(
            workspace=cfg.workspace, sender=cfg.agent or cfg.switchboard, recipients=[args.agent],
            topic=f"bootstrap/{args.agent}",
            body=envelope.control_line("answer") +
            f"\nCanary passed (reply in {result['latency_seconds']}s). "
            "You may now retire your old coord wakes, then list what you retired.")
        res = t.record(cfg.channel, envelope.note_for(env))
        if res.state != "ok":
            print(f"canary: pass NOT announced ({res.detail})", file=sys.stderr)
            return RC_ACTION
        canary.mark_announced(cfg, result["message_id"])
    return {"PASS": RC_OK, "PENDING": RC_ACTION, "NONE": RC_ACTION}.get(result["state"], RC_UNKNOWN)


def cmd_resolve(cfg, args) -> int:
    journal = Journal(cfg.local_dir / "journal.json")
    if args.key not in journal.entries and not args.key.startswith("deadline:"):
        print(f"resolve: no journal entry {args.key}", file=sys.stderr)
        return RC_USAGE
    journal.mark(args.key, "resolved", resolved_note=args.note or "")
    if args.key.startswith("route:"):
        print("a resolved route whose message never landed is routed again on the next cycle")
    print(f"resolved {args.key}")
    return RC_OK


def cmd_route(cfg, args) -> int:
    t = _transport(args)
    res = t.file_download(cfg.resolved_routing_path)
    if not res.readable:
        print(f"route: routing.md unreadable ({res.detail})", file=sys.stderr)
        return RC_UNKNOWN
    rules, errors = routing.parse(res.text)
    for e in errors:
        print(f"route: {e}", file=sys.stderr)
    chosen = routing.route([n.strip() for n in args.needs.split(",")], rules)
    if chosen is None:
        print("no rule matches: the switchboard would ask the operator")
    else:
        print(f"-> {chosen.target} (fallback {chosen.fallback}; rule line {chosen.rule.line})")
    return RC_OK if not errors else RC_ACTION


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="fulcra-switchboard")
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument("--config", help="path to the host-local config JSON")
    p.add_argument("--timeout", type=float, default=30.0, help="per Fulcra call, seconds")
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("run", help="run the switchboard daemon (no model)")
    s.add_argument("--once", action="store_true")
    s.add_argument("--fold-only", action="store_true", help="read and publish; route nothing")
    s.set_defaults(func=cmd_run)

    s = sub.add_parser("summary", help="what is waiting on the operator and on you")
    s.add_argument("--details", action="store_true")
    s.add_argument("--json", action="store_true")
    s.add_argument("--no-cache", action="store_true")
    s.set_defaults(func=cmd_summary)

    s = sub.add_parser("exit-check", help="rc 0 current, 1 owe a reply, 3 unknown")
    s.add_argument("--json", action="store_true")
    s.add_argument("--no-cache", action="store_true")
    s.set_defaults(func=cmd_exit_check)

    s = sub.add_parser("send", help="send a workspace message with a control line")
    s.add_argument("--to", help="comma-separated recipient agent names")
    s.add_argument("--verb", choices=sorted(envelope.VERBS))
    s.add_argument("--topic")
    s.add_argument("--reply-to")
    s.add_argument("--needs")
    s.add_argument("--pri", choices=["P1", "P2", "P3"])
    s.add_argument("--ref")
    s.add_argument("--nonce")
    s.add_argument("--text", help="body text after the control line")
    s.add_argument("--ack", action="store_true", help="send a plain ack (answers nothing)")
    s.set_defaults(func=cmd_send)

    s = sub.add_parser("hook", help="Claude Code hook handler (reads hook JSON on stdin)")
    s.add_argument("event", choices=["session-start", "prompt-submit", "stop"])
    s.set_defaults(func=cmd_hook)

    s = sub.add_parser("install-hooks", help="print Claude Code hook settings to review")
    s.add_argument("--print", action="store_true", default=True)
    s.set_defaults(func=cmd_install_hooks)

    s = sub.add_parser("bootstrap", help="print the bootstrap prompt for one agent")
    s.add_argument("--agent", required=True)
    s.add_argument("--variant", choices=bootstrap.VARIANTS, default="same-account")
    s.add_argument("--sponsor")
    s.set_defaults(func=cmd_bootstrap)

    s = sub.add_parser("canary", help="prove an agent runs after its wake")
    s.add_argument("action", choices=["send", "check"])
    s.add_argument("--agent", required=True)
    s.add_argument("--notify", action="store_true", help="on PASS, tell the agent it may retire old wakes")
    s.set_defaults(func=cmd_canary)

    s = sub.add_parser("resolve", help="clear an unresolved switchboard action after checking it")
    s.add_argument("key")
    s.add_argument("--note")
    s.set_defaults(func=cmd_resolve)

    s = sub.add_parser("route", help="dry-run routing.md for some needs")
    s.add_argument("--needs", required=True)
    s.set_defaults(func=cmd_route)
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        cfg = config_mod.load(args.config)
    except config_mod.ConfigError as exc:
        if args.command == "hook":
            # A hook without config says nothing rather than failing the session.
            return RC_OK
        print(f"fulcra-switchboard: {exc}", file=sys.stderr)
        return RC_USAGE
    return args.func(cfg, args)


if __name__ == "__main__":
    sys.exit(main())
