"""No test in this package may touch the live platform.

Every route to Fulcra goes through `transport._run`; it is stubbed to raise
here, so a test that reaches the network by omission fails by name instead of
silently calling the real CLI (the coord-mesh lesson: a test that passes on a
credentialed laptop and fails on CI measured the network, not the code).
"""
import uuid

import pytest

from fulcra_switchboard import config as config_mod, envelope, transport
from fulcra_switchboard.transport import EMPTY, ERROR, OK, Result


@pytest.fixture(autouse=True)
def _no_network(monkeypatch, tmp_path):
    def refuse(*a, **k):
        raise AssertionError("test reached the real fulcra-api CLI")
    monkeypatch.setattr(transport, "_run", refuse)
    for var in ("FULCRA_SWITCHBOARD_AGENT", "FULCRA_SWITCHBOARD_CONFIG",
                "FULCRA_SWITCHBOARD_STATE_DIR"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.chdir(tmp_path)


class FakeTransport:
    """In-memory channel + file store with the CliTransport method surface."""

    def __init__(self):
        self.rows = []
        self.files = {}
        self.fail_reads = False
        self.fail_downloads = set()
        self.records = []

    # channel
    def get_records(self, data_type, start, end):
        if self.fail_reads:
            return Result(ERROR, detail="simulated outage")
        rows = list(self.rows)
        return Result(OK if rows else EMPTY, rows=rows)

    def record(self, data_type, note):
        self.records.append(note)
        self.rows.append({"id": str(uuid.uuid4()), "note": note})
        return Result(OK, text="upload id")

    # files
    def file_download(self, remote):
        if remote in self.fail_downloads or remote not in self.files:
            return Result(ERROR, detail="simulated download failure")
        return Result(OK, text=self.files[remote])

    def file_upload(self, remote, text):
        self.files[remote] = text
        return Result(OK)

    # helpers
    def post(self, **kw):
        env = envelope.build(workspace=kw.pop("workspace", "team"), **kw)
        self.rows.append({"id": str(uuid.uuid4()), "note": envelope.note_for(env)})
        return env


@pytest.fixture
def fake():
    return FakeTransport()


@pytest.fixture
def cfg(tmp_path):
    return config_mod.from_dict({
        "workspace": "team",
        "channel": "MomentAnnotation/00000000-0000-4000-8000-000000000001",
        "front_door": "front-door",
        "switchboard": "switchboard",
        "operator": "the operator",
        "expected_agents": ["searcher", "coder"],
        "agents": {"searcher": {"wake": "search-route"}},
        "wake_routes": {"search-route": {"argv": ["true"]}},
        "notify": {"argv": ["true"]},
        "state_dir": str(tmp_path / "state"),
    })


@pytest.fixture
def routing_text():
    return ("# Routing\n\nProse is ignored.\n\n"
            "- needs: x-search -> searcher; fallback: operator\n"
            "- needs: code, review -> coder; fallback: front-door\n")
