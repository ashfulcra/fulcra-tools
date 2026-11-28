import io
import json
from datetime import datetime, timedelta, timezone

import pytest

from fulcra_switchboard import bootstrap, canary, cli, envelope, exit_check, hooks, summary as summ
from fulcra_switchboard.switchboard import Switchboard


def write_config(path, data):
    path.write_text(json.dumps(data))
    return path


NOW = datetime.now(timezone.utc).replace(microsecond=0)


def _iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _publish(cfg, fake, now=NOW):
    Switchboard(cfg, fake, runner=lambda *a, **k: 0).cycle(now)


def _owed(cfg, fake):
    return fake.post(sender="coder", recipients=["searcher"], topic="task/x",
                     body=envelope.control_line("assign"), sent_at=_iso(NOW - timedelta(minutes=10)))


def test_summary_known_counts_and_unknown_on_failure(cfg, fake):
    cfg.agent = "searcher"
    fake.post(sender="coder", recipients=["front-door"], topic="t",
              body=envelope.control_line("ask"), sent_at=_iso(NOW - timedelta(hours=30)))
    _owed(cfg, fake)
    _publish(cfg, fake)
    s, _ = summ.load(cfg, fake, use_cache=False)
    assert s.known and len(s.asks) == 1 and len(s.mine) == 1
    assert "1 waiting on the operator (oldest 1.2d)" in s.headline("the operator")
    fake.fail_downloads.add(cfg.resolved_state_path)
    s2, st2 = summ.load(cfg, fake, use_cache=False)
    assert not s2.known and st2 is None and s2.headline("x").startswith("blockers: unknown")


def test_offer_once_per_digest_version(cfg, fake):
    fake.post(sender="coder", recipients=["front-door"], topic="t",
              body=envelope.control_line("ask"), sent_at=_iso(NOW))
    _publish(cfg, fake)
    s, _ = summ.load(cfg, fake, use_cache=False)
    assert summ.should_offer(cfg, s)
    summ.mark_offered(cfg, s)
    assert not summ.should_offer(cfg, s)


def test_exit_check_states(cfg, fake):
    cfg.agent = "searcher"
    item = _owed(cfg, fake)
    _publish(cfg, fake)
    s, st = summ.load(cfg, fake, use_cache=False)
    assert exit_check.check(cfg, s, st).rc == exit_check.RC_ACTION
    # An ack recorded this session does not count as handled.
    exit_check.record_sent(cfg, {"message_id": "m1", "kind": "ack",
                                 "in_reply_to": item["message_id"], "sent_at": _iso(NOW)})
    assert exit_check.check(cfg, s, st).rc == exit_check.RC_ACTION
    # A real reply sent this session does, before the switchboard reads it back.
    exit_check.record_sent(cfg, {"message_id": "m2", "kind": "reply",
                                 "in_reply_to": item["message_id"], "sent_at": _iso(NOW)})
    assert exit_check.check(cfg, s, st).rc == exit_check.RC_CURRENT
    cfg.agent = ""
    assert exit_check.check(cfg, s, st).rc == exit_check.RC_UNKNOWN
    cfg.agent = "searcher"
    assert exit_check.check(cfg, summ.Summary(known=False, reason="x"), None).rc == exit_check.RC_UNKNOWN


def test_stop_hook_blocks_once_per_item_and_respects_stop_hook_active(cfg, fake, capsys):
    cfg.agent = "searcher"
    _owed(cfg, fake)
    _publish(cfg, fake)
    payload = json.dumps({"session_id": "s1"})
    hooks.run("stop", cfg, fake, payload)
    out = json.loads(capsys.readouterr().out)
    assert out["decision"] == "block" and "task/x" in out["reason"]
    hooks.run("stop", cfg, fake, payload)
    assert capsys.readouterr().out == ""
    hooks.run("stop", cfg, fake, json.dumps({"session_id": "s2", "stop_hook_active": True}))
    assert capsys.readouterr().out == ""


def test_stop_hook_never_blocks_on_unknown(cfg, fake, capsys):
    cfg.agent = "searcher"
    hooks.run("stop", cfg, fake, json.dumps({"session_id": "s1"}))
    assert capsys.readouterr().out == ""


def test_session_start_injects_headline_offer_and_routing(cfg, fake, capsys, routing_text):
    fake.files[cfg.resolved_routing_path] = routing_text
    fake.post(sender="coder", recipients=["front-door"], topic="t",
              body=envelope.control_line("ask"), sent_at=_iso(NOW))
    _publish(cfg, fake)
    hooks.run("session-start", cfg, fake, "{}")
    ctx = json.loads(capsys.readouterr().out)["hookSpecificOutput"]["additionalContext"]
    assert "1 waiting on the operator" in ctx and "Want to see them?" in ctx
    assert "needs x-search -> searcher" in ctx
    hooks.run("prompt-submit", cfg, fake, "{}")
    assert capsys.readouterr().out == ""   # same digest: no repeat


@pytest.mark.parametrize("variant", bootstrap.VARIANTS)
def test_bootstrap_variants_render_completely(cfg, variant):
    text = bootstrap.render(cfg, "searcher", variant, sponsor="front-door")
    assert "searcher" in text and "$" not in text
    assert "retire" in text.lower() and "coord-v5" in text


def test_bootstrap_sponsored_needs_a_sponsor(cfg):
    with pytest.raises(bootstrap.BootstrapError):
        bootstrap.render(cfg, "searcher", "sponsored")


def test_canary_passes_only_on_the_agents_nonce_reply(cfg, fake):
    env, err = canary.send(cfg, fake, "searcher", sender="front-door")
    assert env and not err
    nonce = envelope.parse_control(env["body"])["nonce"]
    assert canary.check(cfg, fake, "searcher")["state"] == "PENDING"
    fake.post(sender="intruder", recipients=["front-door"], topic=env["topic"], kind="reply",
              in_reply_to=env["message_id"], body=envelope.control_line("answer", nonce=nonce))
    fake.post(sender="searcher", recipients=["front-door"], topic=env["topic"], kind="reply",
              in_reply_to=env["message_id"], body=envelope.control_line("answer", nonce="wrong"))
    assert canary.check(cfg, fake, "searcher")["state"] == "PENDING"
    fake.post(sender="searcher", recipients=["front-door"], topic=env["topic"], kind="reply",
              in_reply_to=env["message_id"], body=envelope.control_line("answer", nonce=nonce))
    assert canary.check(cfg, fake, "searcher")["state"] == "PASS"
    fake.fail_reads = True
    assert canary.check(cfg, fake, "searcher")["state"] == "UNKNOWN"


# --- actuator tests: the real CLI entry point, end to end over the fake ---

def _cli_config(tmp_path, cfg):
    return write_config(tmp_path / "sb.json", {
        "workspace": cfg.workspace, "channel": cfg.channel, "front_door": cfg.front_door,
        "agent": "coder", "state_dir": cfg.state_dir,
        "expected_agents": ["coder"], "notify": {}})


def test_cli_run_once_send_and_summary_end_to_end(tmp_path, cfg, fake, monkeypatch, capsys):
    monkeypatch.setattr(cli, "CliTransport", lambda timeout: fake)
    path = str(_cli_config(tmp_path, cfg))
    assert cli.main(["--config", path, "send", "--to", "front-door", "--verb", "ask",
                     "--topic", "task/decide", "--text", "pick one"]) == 0
    sent = json.loads(fake.records[0])["coord"]
    assert sent["sender"] == "coder" and sent["body"].startswith("verb: ask")
    assert cli.main(["--config", path, "run", "--once"]) == 0
    capsys.readouterr()
    assert cli.main(["--config", path, "summary", "--no-cache", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["known"] and [a["topic"] for a in out["asks"]] == ["task/decide"]
    assert out["not_bootstrapped"] == ["coder"]


def test_cli_send_requires_a_verb_and_reports_unknown_on_outage(tmp_path, cfg, fake, monkeypatch):
    monkeypatch.setattr(cli, "CliTransport", lambda timeout: fake)
    path = str(_cli_config(tmp_path, cfg))
    assert cli.main(["--config", path, "send", "--to", "x", "--topic", "t"]) == 2
    assert fake.records == []
    fake.fail_reads = True
    assert cli.main(["--config", path, "run", "--once"]) == 3
    assert cli.main(["--config", path, "summary", "--no-cache"]) == 3


def test_hook_without_config_is_silent(monkeypatch, capsys):
    monkeypatch.setattr("sys.stdin", io.StringIO("{}"))
    assert cli.main(["hook", "stop"]) == 0
    assert capsys.readouterr().out == ""
