import json
from datetime import datetime, timedelta, timezone

from fulcra_switchboard import envelope, state as statefile, summary as summ
from fulcra_switchboard.switchboard import Switchboard

T0 = datetime(2030, 1, 1, 12, 0, tzinfo=timezone.utc)


class Runner:
    def __init__(self, rc=0):
        self.calls, self.rc = [], rc

    def __call__(self, argv, *, stdin="", env=None, timeout=120.0):
        self.calls.append({"argv": argv, "stdin": stdin, "env": env or {}})
        return self.rc


def _notes(fake):
    return [json.loads(n)["coord"] for n in fake.records]


def _sb(cfg, fake, runner=None):
    return Switchboard(cfg, fake, runner=runner or Runner())


def test_propose_routes_to_rule_target_wakes_once_and_never_duplicates(cfg, fake, routing_text):
    fake.files[cfg.resolved_routing_path] = routing_text
    prop = fake.post(sender="coder", recipients=["switchboard"], topic="task/find-posts",
                     body=envelope.control_line("propose", needs=["x-search"]),
                     sent_at="2030-01-01T11:59:00Z")
    runner = Runner()
    sb = _sb(cfg, fake, runner)
    report = sb.cycle(T0)
    assert report.read_ok
    assign = _notes(fake)[0]
    assert assign["recipients"] == ["searcher"] and assign["in_reply_to"] == prop["message_id"]
    assert envelope.parse_control(assign["body"])["verb"] == "assign"
    assert [c["env"]["SWITCHBOARD_AGENT"] for c in runner.calls if "SWITCHBOARD_AGENT" in c["env"]] == ["searcher"]

    # Restart from disk: same proposal, no second assign, no second wake.
    sb2 = _sb(cfg, fake, runner)
    sb2.cycle(T0 + timedelta(minutes=5))
    assert len([n for n in _notes(fake) if envelope.parse_control(n["body"]).get("verb") == "assign"]) == 1
    assert len([c for c in runner.calls if "SWITCHBOARD_AGENT" in c["env"]]) == 1


def test_untagged_or_unrouted_work_becomes_an_ask_not_a_guess(cfg, fake, routing_text):
    fake.files[cfg.resolved_routing_path] = routing_text
    fake.post(sender="coder", recipients=["switchboard"], topic="task/garden",
              body=envelope.control_line("propose", needs=["gardening"]),
              sent_at="2030-01-01T11:59:00Z")
    _sb(cfg, fake).cycle(T0)
    ask = _notes(fake)[0]
    assert ask["recipients"] == ["front-door"]
    assert envelope.parse_control(ask["body"])["verb"] == "ask"
    # The next cycle reads that ask back and surfaces it to the operator.
    _sb(cfg, fake).cycle(T0 + timedelta(minutes=5))
    st = statefile.parse(fake.files[cfg.resolved_state_path])
    assert [a["topic"] for a in st["asks"]] == ["task/garden"]


def test_read_failure_never_advances_and_readers_go_unknown(cfg, fake):
    sb = _sb(cfg, fake)
    assert sb.cycle(T0).read_ok
    fake.fail_reads = True
    later = T0 + timedelta(minutes=45)
    report = sb.cycle(later)
    assert not report.read_ok
    st = statefile.parse(fake.files[cfg.resolved_state_path])
    assert st["checked_at"] == "2030-01-01T12:00:00Z" and st["read_error"]
    s = summ.from_state(st, cfg, later)
    assert not s.known and "blockers: unknown" in s.headline("op")


def test_heartbeat_republishes_when_nothing_changed(cfg, fake):
    sb = _sb(cfg, fake)
    assert sb.cycle(T0).published
    assert not sb.cycle(T0 + timedelta(minutes=5)).published
    assert sb.cycle(T0 + timedelta(minutes=16)).published
    st = statefile.parse(fake.files[cfg.resolved_state_path])
    assert st["checked_at"] == "2030-01-01T12:16:00Z"


def test_malformed_notes_are_quarantined_and_do_not_stall(cfg, fake):
    fake.rows.append({"id": "bad-1", "note": "{not json"})
    fake.post(sender="coder", recipients=["front-door"], topic="t",
              body=envelope.control_line("ask"), sent_at="2030-01-01T11:00:00Z")
    report = _sb(cfg, fake).cycle(T0)
    assert report.read_ok and report.quarantined == 1 and report.asks == 1


def test_unconfigured_wake_is_a_persistent_unresolved_ask(cfg, fake, routing_text):
    cfg.agents["searcher"] = {"wake": "missing-route"}
    fake.files[cfg.resolved_routing_path] = routing_text
    fake.post(sender="coder", recipients=["switchboard"], topic="task/x",
              body=envelope.control_line("propose", needs=["x-search"]),
              sent_at="2030-01-01T11:59:00Z")
    sb = _sb(cfg, fake)
    sb.cycle(T0)
    report = sb.cycle(T0 + timedelta(minutes=5))
    assert any("not configured" in u["topic"] for u in report.unresolved)


def test_crash_between_claim_and_result_is_surfaced_not_retried(cfg, fake):
    sb = _sb(cfg, fake)
    sb.journal.claim("wake:abc", agent="searcher", claimed_at="2030-01-01T11:00:00Z")
    report = sb.cycle(T0)
    assert any("outcome unknown" in u["topic"] for u in report.unresolved)
    assert fake.records == []


def test_accept_deadline_surfaces_and_accept_clears_it(cfg, fake, routing_text):
    fake.files[cfg.resolved_routing_path] = routing_text
    fake.post(sender="coder", recipients=["switchboard"], topic="task/x",
              body=envelope.control_line("propose", needs=["x-search"]),
              sent_at="2030-01-01T11:59:00Z")
    sb = _sb(cfg, fake)
    sb.cycle(T0)
    assign = _notes(fake)[0]
    late = T0 + timedelta(hours=3)
    assert any("has not accepted" in u["topic"] for u in sb.cycle(late).unresolved)
    fake.post(sender="searcher", recipients=["switchboard"], topic="task/x", kind="reply",
              in_reply_to=assign["message_id"], body=envelope.control_line("accept"),
              sent_at="2030-01-01T15:01:00Z")
    assert not any("has not accepted" in u["topic"]
                   for u in sb.cycle(late + timedelta(minutes=5)).unresolved)


def test_front_door_is_notified_once_per_digest_version(cfg, fake):
    fake.post(sender="coder", recipients=["front-door"], topic="t",
              body=envelope.control_line("ask"), sent_at="2030-01-01T11:00:00Z")
    runner = Runner()
    sb = _sb(cfg, fake, runner)
    assert sb.cycle(T0).notified
    assert not sb.cycle(T0 + timedelta(minutes=5)).notified
    digest = json.loads(runner.calls[0]["stdin"])
    assert digest["asks"][0]["topic"] == "t" and "body" not in digest["asks"][0]
    fake.post(sender="coder", recipients=["front-door"], topic="t2",
              body=envelope.control_line("blocked"), sent_at="2030-01-01T12:01:00Z")
    assert sb.cycle(T0 + timedelta(minutes=10)).notified


def test_fold_only_routes_nothing(cfg, fake, routing_text):
    fake.files[cfg.resolved_routing_path] = routing_text
    fake.post(sender="coder", recipients=["switchboard"], topic="task/x",
              body=envelope.control_line("propose", needs=["x-search"]),
              sent_at="2030-01-01T11:59:00Z")
    _sb(cfg, fake).cycle(T0, fold_only=True)
    assert fake.records == []
    st = statefile.parse(fake.files[cfg.resolved_state_path])
    assert st["agents"]["switchboard"]["open"][0]["verb"] == "propose"
    assert st["coverage"]["not_bootstrapped"] == ["coder", "searcher"]
