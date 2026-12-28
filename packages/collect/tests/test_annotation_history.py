from uuid import uuid4

import pytest

from fulcra_collect.annotation_history import annotation_event
from fulcra_common.v1 import record_id_for


def sample():
    uid, definition = str(uuid4()), str(uuid4())
    binding = "com.fulcradynamics.annotation." + definition
    raw = dict(id=str(uuid4()), metadata=dict(id=definition, fulcra_userid=uid,
               fulcra_source_id=binding, deleted_at=None), source_id=binding,
               tags=[str(uuid4())], sources=[binding, "com.fulcra.attention.v2.0000000000000001"],
               note="Example — https://example.org/",
               recorded_at=dict(start_time="2025-01-01T04:00:00.005+04:00",
                                end_time="2025-01-01T04:00:02.100+04:00"))
    return raw, dict(account_id=uid, source_type="DurationAnnotation/" + definition,
                     destination="Event/" + str(uuid4()), stream="attention")


def test_attention_keeps_identity_and_precision():
    raw, opts = sample()
    row = annotation_event(raw, **opts)
    assert row["id"] == record_id_for(opts["destination"], raw["sources"][1])
    assert row["title"] == "Example" and row["url"] == "https://example.org/"
    assert row["tags"] == raw["tags"] and set(row["sources"]) == set(raw["sources"])
    assert row["duration_seconds"] == 2.095
    assert row["external_ids"]["device"] is None
    assert annotation_event(raw, **opts) == row


@pytest.mark.parametrize("problem", ["owner", "definition", "ambiguous", "deleted", "bad_note"])
def test_hold_unsafe_input(problem):
    raw, opts = sample()
    if problem == "owner":
        opts["account_id"] = str(uuid4())
    if problem == "definition":
        opts["source_type"] = "DurationAnnotation/" + str(uuid4())
    if problem == "ambiguous":
        raw["sources"].append("com.fulcra.attention.v3.ffffffffffffffff")
    if problem == "deleted":
        raw["metadata"]["deleted_at"] = "2025-01-01"
    if problem == "bad_note":
        raw["note"] = "unstructured"
    with pytest.raises(ValueError):
        annotation_event(raw, **opts)


@pytest.mark.parametrize(("stream", "importer"), [("watched", "trakt"), ("listened", "lastfm")])
def test_media_uses_live_id_without_inventing_enrichment(stream, importer):
    raw, opts = sample()
    opts["stream"] = stream
    primary = f"com.fulcra.media.{importer}.v1.synthetic"
    raw.update(sources=[raw["source_id"], primary], note="Original")
    row = annotation_event(raw, **opts)
    assert row["id"] == record_id_for(opts["destination"], primary)
    assert row["category"] == stream and row["importer"] == importer
    assert row["title"] is row["service"] is row["external_ids"] is None
    assert row["note"] == "Original"
