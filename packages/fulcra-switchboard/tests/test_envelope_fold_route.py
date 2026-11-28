import json

import pytest

from fulcra_switchboard import envelope, fold, route


def _msg(**kw):
    env = envelope.build(workspace="team", **kw)
    return envelope.parse_rows([{"id": "r-" + env["message_id"], "note": envelope.note_for(env)}],
                               "team").messages[0], env


def test_build_is_schema_valid_and_rejects_extra_fields():
    env = envelope.build(workspace="team", sender="a", recipients=["b"], topic="task/x",
                         body=envelope.control_line("assign", needs=["x-search"], pri="P2"))
    assert envelope.validate(env) == []
    assert json.loads(envelope.note_for(env))["coord"]["protocol"] == "fulcra.workspaces/1"
    env["priority"] = "P1"
    assert any("unexpected field" in e for e in envelope.validate(env))


def test_control_line_round_trip_and_unknown_verb_is_blank():
    ctl = envelope.parse_control("verb: propose; needs: x-search, code; pri: P1\nmore text")
    assert ctl["verb"] == "propose" and ctl["needs"] == "x-search, code" and ctl["pri"] == "P1"
    assert envelope.parse_control("verb: frobnicate")["verb"] == ""
    assert envelope.parse_control("just prose") == {}
    with pytest.raises(envelope.EnvelopeError):
        envelope.control_line("assign", ref="a;b")


def test_quarantine_counts_bad_notes_and_skips_foreign_ones():
    good = envelope.build(workspace="team", sender="a", recipients=["b"], topic="t", body="hi")
    other_ws = dict(good, workspace="elsewhere")
    rows = [{"id": "1", "note": envelope.note_for(good)},
            {"id": "2", "note": "not json"},
            {"id": "3", "note": None},
            {"id": "4", "note": json.dumps({"coord": dict(good, protocol="fulcra.workspaces/1",
                                                          recipients=[])})},
            {"id": "5", "note": envelope.note_for(other_ws)},
            {"id": "6", "note": json.dumps({"v": 1, "mid": "legacy"})}]
    parsed = envelope.parse_rows(rows, "team")
    assert len(parsed.messages) == 1
    assert {rid for rid, _ in parsed.quarantined} == {"2", "3", "4"}
    assert parsed.foreign == 2


def test_obligation_closes_only_on_a_non_ack_reply_from_a_recipient():
    ask, ask_env = _msg(sender="worker", recipients=["front-door"], topic="task/x",
                        body=envelope.control_line("ask"))
    forged, _ = _msg(sender="intruder", recipients=["worker"], topic="task/x", kind="reply",
                     in_reply_to=ask.message_id, body=envelope.control_line("answer"))
    ack, _ = _msg(sender="front-door", recipients=["worker"], topic="task/x", kind="ack",
                  in_reply_to=ask.message_id, body="received")
    result = fold.fold([ask, forged, ack], front_door="front-door")
    item = result.items[ask.message_id]
    assert item.open and item.acked
    assert [i.message.message_id for i in result.asks] == [ask.message_id]

    answer, _ = _msg(sender="front-door", recipients=["worker"], topic="task/x", kind="reply",
                     in_reply_to=ask.message_id, body=envelope.control_line("answer"))
    result = fold.fold([ask, forged, ack, answer], front_door="front-door")
    assert not result.items[ask.message_id].open
    assert result.asks == []


def test_terminal_verbs_open_nothing_so_chains_end():
    done, _ = _msg(sender="worker", recipients=["front-door"], topic="t",
                   body=envelope.control_line("done"))
    plain, _ = _msg(sender="worker", recipients=["front-door"], topic="t", body="a request")
    reply, _ = _msg(sender="worker", recipients=["front-door"], topic="t", kind="reply",
                    in_reply_to=plain.message_id, body="thanks")
    result = fold.fold([done, plain, reply], front_door="front-door")
    assert done.message_id not in result.items
    assert plain.message_id in result.items
    assert reply.message_id not in result.items


def test_ask_ids_are_stable_across_order_and_restart():
    msgs = [_msg(sender=f"w{i}", recipients=["front-door"], topic="t",
                 body=envelope.control_line("ask"))[0] for i in range(5)]
    a = fold.stable_ask_ids([m.message_id for m in msgs])
    b = fold.stable_ask_ids([m.message_id for m in reversed(msgs)])
    assert a == b and len(set(a.values())) == 5


def test_second_different_answer_to_an_ask_is_a_conflict():
    ask, _ = _msg(sender="worker", recipients=["front-door"], topic="t",
                  body=envelope.control_line("ask"))
    yes, _ = _msg(sender="front-door", recipients=["worker"], topic="t", kind="reply",
                  in_reply_to=ask.message_id, body=envelope.control_line("answer"),
                  sent_at="2030-01-01T00:00:00Z")
    no, _ = _msg(sender="front-door", recipients=["worker"], topic="t", kind="reply",
                 in_reply_to=ask.message_id, body=envelope.control_line("decline"),
                 sent_at="2030-01-01T00:01:00Z")
    result = fold.fold([ask, yes, no], front_door="front-door")
    assert result.items[ask.message_id].closed_by == yes.message_id
    assert result.conflicts == [(ask.message_id, no.message_id)]
    assert fold.digest_version(result) != fold.digest_version(fold.fold([ask, yes], front_door="front-door"))


def test_routing_rules_first_match_hyphenated_tags_and_errors(routing_text):
    rules, errors = route.parse(routing_text + "- needs: -> nobody\n")
    assert len(rules) == 2 and len(errors) == 1
    r = route.route(["x-search"], rules)
    assert r.target == "searcher" and r.fallback == "operator" and r.rule.line == 5
    assert route.route(["review"], rules).target == "coder"
    assert route.route([], rules) is None
    assert route.route(["gardening"], rules) is None
