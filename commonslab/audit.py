"""Deterministic, hash-chained JSONL for Experiment 20.

The existing nursery log intentionally records wall-clock time.  Experiment 20
needs byte-identical reruns, so this variant commits to logical simulation time
instead.  It is tamper-evident, not tamper-proof.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

GENESIS = "0" * 64


def canonical(value: Any) -> bytes:
    """Return the experiment's canonical JSON representation."""

    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")


def digest(value: Any) -> str:
    return hashlib.sha256(canonical(value)).hexdigest()


def _line_digest(seq: int, tick: int, previous: str, record: dict[str, Any]) -> str:
    return digest({"seq": seq, "tick": tick, "prev": previous, "record": record})


@dataclass(frozen=True)
class Verification:
    ok: bool
    lines: int
    head: str
    problem: str = ""


class EventLog:
    """Append deterministic events and retain an immutable in-memory copy."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.exists() and self.path.stat().st_size:
            raise FileExistsError(f"refusing to append to existing event log: {self.path}")
        self._file = self.path.open("w", encoding="utf-8")
        self.seq = 0
        self.head = GENESIS
        self.records: list[dict[str, Any]] = []

    def append(self, tick: int, record: dict[str, Any]) -> str:
        # Round-tripping prevents a caller from changing a record after its hash
        # was written and also fails early on non-JSON values.
        stable = json.loads(canonical(record))
        line_hash = _line_digest(self.seq, tick, self.head, stable)
        line = {
            "hash": line_hash,
            "prev": self.head,
            "record": stable,
            "seq": self.seq,
            "tick": tick,
        }
        self._file.write(canonical(line).decode("utf-8") + "\n")
        self._file.flush()
        self.records.append(stable)
        self.seq += 1
        self.head = line_hash
        return line_hash

    def close(self) -> None:
        if not self._file.closed:
            self._file.close()

    def __enter__(self) -> "EventLog":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()


def verify(path: str | Path) -> Verification:
    previous = GENESIS
    count = 0
    try:
        handle = Path(path).open(encoding="utf-8")
    except OSError as exc:
        return Verification(False, 0, previous, f"cannot open log: {exc}")
    with handle:
        for line_number, raw in enumerate(handle, start=1):
            try:
                line = json.loads(raw)
                expected_keys = {"hash", "prev", "record", "seq", "tick"}
                if set(line) != expected_keys:
                    raise ValueError("unexpected line fields")
                expected = _line_digest(
                    line["seq"], line["tick"], line["prev"], line["record"]
                )
            except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
                return Verification(False, count, previous, f"line {line_number}: unreadable ({exc})")
            if line["seq"] != count or line["prev"] != previous:
                return Verification(False, count, previous, f"line {line_number}: chain broken")
            if line["hash"] != expected:
                return Verification(False, count, previous, f"line {line_number}: hash mismatch")
            previous = line["hash"]
            count += 1
    return Verification(True, count, previous)


def read_records(path: str | Path) -> list[dict[str, Any]]:
    """Read records after verifying the complete chain."""

    result = verify(path)
    if not result.ok:
        raise ValueError(result.problem)
    records: list[dict[str, Any]] = []
    with Path(path).open(encoding="utf-8") as handle:
        for raw in handle:
            records.append(json.loads(raw)["record"])
    return records


def records_digest(records: Iterable[dict[str, Any]]) -> str:
    return digest(list(records))
