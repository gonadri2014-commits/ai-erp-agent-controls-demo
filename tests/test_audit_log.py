from __future__ import annotations

import json
from datetime import datetime
from decimal import Decimal

from erp_agent_demo.audit import AuditLog


def _fill(log: AuditLog) -> None:
    at = datetime(2026, 11, 30, 9, 0)
    log.append(at, "agent", "entry_proposed", amount=Decimal("25.00"))
    log.append(at, "analyst", "entry_approved", entry_id="JE-0001")
    log.append(at, "analyst", "entry_rejected", entry_id="JE-0002")


def test_chain_is_intact(audit):
    _fill(audit)
    assert audit.verify() == (True, "chain intact")
    assert [r["seq"] for r in audit.records()] == [1, 2, 3]


def test_editing_a_past_record_is_detected(audit):
    _fill(audit)
    lines = audit.path.read_text(encoding="utf-8").splitlines()
    record = json.loads(lines[0])
    record["details"]["amount"] = "2500.00"
    lines[0] = json.dumps(record)
    audit.path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    ok, message = audit.verify()
    assert not ok and "record 1" in message


def test_deleting_a_record_is_detected(audit):
    _fill(audit)
    lines = audit.path.read_text(encoding="utf-8").splitlines()
    audit.path.write_text("\n".join(lines[:1] + lines[2:]) + "\n", encoding="utf-8")
    assert audit.verify()[0] is False


def test_reopening_the_log_continues_the_chain(audit):
    _fill(audit)
    reopened = AuditLog(audit.path)
    reopened.append(datetime(2026, 12, 1), "agent", "model_reply")
    assert reopened.verify() == (True, "chain intact")
    assert reopened.records()[-1]["seq"] == 4
