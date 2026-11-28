import json

from fulcra_switchboard import transport


def test_get_records_failure_and_partial_parse_are_unknown(monkeypatch):
    t = transport.CliTransport()
    monkeypatch.setattr(transport, "_run", lambda args, **k: (1, "", "auth expired"))
    assert t.get_records("MomentAnnotation/x", "a", "b").unknown

    good = json.dumps({"id": "1", "note": "{}"})
    monkeypatch.setattr(transport, "_run", lambda args, **k: (0, good + "\n{broken\n", ""))
    res = t.get_records("MomentAnnotation/x", "a", "b")
    assert res.unknown and "partial" in res.detail

    monkeypatch.setattr(transport, "_run", lambda args, **k: (0, "", ""))
    res = t.get_records("MomentAnnotation/x", "a", "b")
    assert res.readable and res.state == transport.EMPTY


def test_get_records_accepts_array_or_lines_and_dedups(monkeypatch):
    rows = [{"id": "1", "note": "a"}, {"id": "1", "note": "a"}, {"id": "2", "note": "b"}]
    t = transport.CliTransport()
    for out in (json.dumps(rows), "\n".join(json.dumps(r) for r in rows)):
        monkeypatch.setattr(transport, "_run", lambda args, _o=out, **k: (0, _o, ""))
        assert [r["id"] for r in t.get_records("MomentAnnotation/x", "a", "b").rows] == ["1", "2"]


def test_record_pipes_the_note_as_a_json_string(monkeypatch):
    seen = {}

    def fake_run(args, *, stdin=None, timeout=None):
        seen["args"], seen["stdin"] = args, stdin
        return 0, "upload-id", ""
    monkeypatch.setattr(transport, "_run", fake_run)
    note = json.dumps({"coord": {"x": 1}})
    assert transport.CliTransport().record("MomentAnnotation/abc", note).state == transport.OK
    assert seen["args"] == ["record", "MomentAnnotation/abc"]
    assert json.loads(seen["stdin"]) == {"note": note}


def test_download_failure_is_error_not_absent(monkeypatch):
    monkeypatch.setattr(transport, "_run", lambda args, **k: (1, "", "not found"))
    assert transport.CliTransport().file_download("workspace/x/y.md").unknown
