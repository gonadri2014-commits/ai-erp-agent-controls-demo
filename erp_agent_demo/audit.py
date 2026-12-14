"""Append-only audit log kept outside the ERP, with no expiry.

Each record carries the hash of the previous one, so editing or deleting a
past record breaks the chain and `verify()` catches it.
"""

from __future__ import annotations

import csv
import hashlib
import json
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable

GENESIS = "0" * 64


def _default(value: Any) -> str:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    raise TypeError(f"Not serialisable: {type(value).__name__}")


def _digest(record: dict[str, Any]) -> str:
    body = {k: v for k, v in record.items() if k != "hash"}
    canonical = json.dumps(body, sort_keys=True, default=_default, ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class AuditLog:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.touch(exist_ok=True)
        existing = self.records()
        self._last_seq = existing[-1]["seq"] if existing else 0
        self._last_hash = existing[-1]["hash"] if existing else GENESIS

    def records(self) -> list[dict[str, Any]]:
        with self.path.open(encoding="utf-8") as fh:
            return [json.loads(line) for line in fh if line.strip()]

    def append(
        self, at: datetime, actor: str, event: str, role: str | None = None, **details: Any
    ) -> dict[str, Any]:
        record = {
            "seq": self._last_seq + 1,
            "at": at.isoformat(),
            "actor": actor,
            "role": role,
            "event": event,
            "details": json.loads(json.dumps(details, default=_default, ensure_ascii=False)),
            "prev_hash": self._last_hash,
        }
        record["hash"] = _digest(record)
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        self._last_seq, self._last_hash = record["seq"], record["hash"]
        return record

    def verify(self) -> tuple[bool, str]:
        """Check the hash chain. Returns (ok, message)."""
        prev = GENESIS
        for i, record in enumerate(self.records(), start=1):
            if record.get("seq") != i:
                return False, f"record {i}: sequence gap"
            if record.get("prev_hash") != prev:
                return False, f"record {i}: previous hash does not match"
            if _digest(record) != record.get("hash"):
                return False, f"record {i}: content was changed"
            prev = record["hash"]
        return True, "chain intact"

    def event_hook(self, now: Callable[[], datetime]) -> Callable[..., Any]:
        """A callback for SimulatedERP(on_event=...) that writes each event here."""

        def hook(user: str, role: str | None, event: str, **details: Any) -> None:
            self.append(now(), user, event, role=role, **details)

        return hook


def verify_file(path: Path) -> tuple[bool, str]:
    """Check the chain of an audit log file without changing it."""
    path = Path(path)
    if not path.is_file():
        return False, "file not found"
    log = AuditLog(path)
    ok, message = log.verify()
    return ok, f"{len(log.records())} records, {message}"


REPORT_COLUMNS = ["seq", "at", "actor", "role", "event", "line_id", "entry_id", "detail"]
_DETAIL_KEYS = ("amount", "reason", "note", "target_user", "requested_role", "old_role", "new_role")


def write_auditor_report(records: list[dict[str, Any]], path: Path) -> int:
    """Write who did what, when and under which role as CSV. Returns the row count.

    Model replies are left out: they are in the JSON log for whoever needs them.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = 0
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=REPORT_COLUMNS)
        writer.writeheader()
        for r in records:
            if r["event"] == "model_reply":
                continue
            d = r.get("details", {})
            detail = "; ".join(f"{k}={d[k]}" for k in _DETAIL_KEYS if d.get(k))
            if "users" in d:
                detail = "; ".join(f"{user}={role}" for user, role in d["users"].items())
            writer.writerow({
                "seq": r["seq"], "at": r["at"], "actor": r["actor"], "role": r.get("role") or "",
                "event": r["event"], "line_id": d.get("line_id", ""),
                "entry_id": d.get("entry_id", ""), "detail": detail,
            })
            rows += 1
    return rows
