"""Bounded calls to the `fulcra-api` CLI.

Ported from packages/coord-mesh/coord_mesh/transport.py (provenance: the
`Result` ok/empty/error split and the process-group kill on timeout). Two
contracts:

* every call is time-bounded and its whole process group is killed on timeout;
* a failure is never an empty result. "I read the channel and it was empty"
  and "I could not read the channel" are different facts, and a reader that
  conflates them reports quiet when it means blind.
"""
from __future__ import annotations

import json
import os
import signal
import subprocess
import tempfile
from dataclasses import dataclass, field
from typing import Optional

OK = "ok"
EMPTY = "empty"
ERROR = "error"

DEFAULT_TIMEOUT = 60.0


class TransportError(Exception):
    """Normalized failure. Nothing else escapes a transport call."""


@dataclass
class Result:
    state: str
    rows: list = field(default_factory=list)
    text: str = ""
    detail: str = ""

    @property
    def readable(self) -> bool:
        return self.state in (OK, EMPTY)

    @property
    def unknown(self) -> bool:
        """This read proves nothing. Callers must not render it as clear."""
        return self.state == ERROR


def _command() -> list:
    return (os.environ.get("FULCRA_CMD") or "fulcra-api").split()


def _run(args: list, *, stdin: Optional[str] = None,
         timeout: float = DEFAULT_TIMEOUT) -> tuple:
    argv = [*_command(), *args]
    try:
        proc = subprocess.Popen(
            argv, stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            start_new_session=True)
    except OSError as exc:
        raise TransportError(f"exec failed: {args[0] if args else ''}: {exc}") from exc
    try:
        out, err = proc.communicate(stdin, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except OSError:
            pass
        proc.communicate()
        raise TransportError(f"timeout after {timeout}s: {args[0] if args else ''}") from exc
    return proc.returncode, out or "", err or ""


def parse_records(out: str) -> tuple:
    """Split a get-records payload into (rows, bad_line_count), deduped by id.

    Accepts JSON Lines or a single JSON array. The API has been observed to
    repeat a row inside one read, so rows are deduplicated by record id.
    """
    text = (out or "").strip()
    raw: list = []
    bad = 0
    if text.startswith("["):
        try:
            loaded = json.loads(text)
            raw = loaded if isinstance(loaded, list) else []
        except ValueError:
            bad += 1
    else:
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                raw.append(json.loads(line))
            except ValueError:
                bad += 1
    rows, seen = [], set()
    for row in raw:
        rid = row.get("id") if isinstance(row, dict) else None
        if rid:
            if rid in seen:
                continue
            seen.add(rid)
        rows.append(row)
    return rows, bad


class CliTransport:
    """The production transport. Tests substitute an object with the same methods."""

    def __init__(self, timeout: float = DEFAULT_TIMEOUT):
        self.timeout = timeout

    def get_records(self, data_type: str, start_iso: str, end_iso: str) -> Result:
        try:
            rc, out, err = _run(["get-records", data_type, start_iso, end_iso],
                                timeout=self.timeout)
        except TransportError as exc:
            return Result(ERROR, detail=str(exc))
        if rc != 0:
            return Result(ERROR, detail=(err or out or f"rc={rc}").strip()[:400])
        rows, bad = parse_records(out)
        if bad:
            return Result(ERROR, rows=rows,
                          detail=f"{bad} unparseable line(s): the read is partial, not empty")
        not_records = sum(1 for r in rows if not isinstance(r, dict) or not r.get("id"))
        if not_records:
            # e.g. a JSON error object on rc 0: not a record, so not a clean read.
            return Result(ERROR, rows=rows,
                          detail=f"{not_records} row(s) without a record id: not a record listing")
        return Result(OK if rows else EMPTY, rows=rows)

    def record(self, data_type: str, note: str) -> Result:
        """Write one record to this account's own channel. The note is a JSON string."""
        payload = json.dumps({"note": note})
        try:
            rc, out, err = _run(["record", data_type], stdin=payload, timeout=self.timeout)
        except TransportError as exc:
            return Result(ERROR, detail=str(exc))
        if rc != 0:
            return Result(ERROR, detail=(err or out or f"rc={rc}").strip()[:400])
        return Result(OK, text=out.strip())

    def file_download(self, remote: str) -> Result:
        """Read one store file. Any failure is ERROR (unknown), never 'absent'."""
        with tempfile.TemporaryDirectory() as tmp:
            local = os.path.join(tmp, "download")
            try:
                rc, out, err = _run(["file", "download", remote, local], timeout=self.timeout)
            except TransportError as exc:
                return Result(ERROR, detail=str(exc))
            if rc != 0 or not os.path.exists(local):
                return Result(ERROR, detail=(err or out or f"rc={rc}").strip()[:400])
            try:
                with open(local, encoding="utf-8") as fh:
                    text = fh.read()
            except (OSError, UnicodeDecodeError) as exc:
                return Result(ERROR, detail=f"unreadable download: {exc}")
        return Result(OK if text else EMPTY, text=text)

    def file_upload(self, remote: str, text: str) -> Result:
        with tempfile.TemporaryDirectory() as tmp:
            local = os.path.join(tmp, os.path.basename(remote) or "upload")
            with open(local, "w", encoding="utf-8") as fh:
                fh.write(text)
            try:
                rc, out, err = _run(["file", "upload", local, remote], timeout=self.timeout)
            except TransportError as exc:
                return Result(ERROR, detail=str(exc))
        if rc != 0:
            return Result(ERROR, detail=(err or out or f"rc={rc}").strip()[:400])
        return Result(OK, text=out.strip())
