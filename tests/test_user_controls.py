"""User administration, denied attempts and the auditor report."""

from __future__ import annotations

import csv
import json
from datetime import datetime

import pytest

from erp_agent_demo.audit import REPORT_COLUMNS, AuditLog, verify_file, write_auditor_report
from erp_agent_demo.erp import PermissionDenied, SegregationOfDutiesError


def _events(audit: AuditLog) -> list[str]:
    return [r["event"] for r in audit.records()]


def test_admin_grants_a_role_and_the_change_is_logged(erp, audit):
    previous = erp.set_role("it", "new.auditor", "auditor")
    assert previous is None and erp.role_of("new.auditor") == "auditor"
    last = audit.records()[-1]
    assert last["event"] == "role_changed" and last["actor"] == "it" and last["role"] == "admin"
    assert last["details"] == {"target_user": "new.auditor", "old_role": None, "new_role": "auditor"}


def test_admin_cannot_change_their_own_access(erp, audit):
    with pytest.raises(SegregationOfDutiesError):
        erp.set_role("it", "it", "gl_analyst")
    assert erp.role_of("it") == "admin"
    assert _events(audit)[-1] == "sod_blocked"


def test_unknown_role_is_refused(erp):
    with pytest.raises(ValueError):
        erp.set_role("it", "someone", "superuser")


def test_only_an_admin_manages_users_and_the_attempt_is_logged(erp, audit):
    with pytest.raises(PermissionDenied):
        erp.set_role("analyst", "agent", "gl_analyst")
    assert erp.role_of("agent") == "ai_agent"
    last = audit.records()[-1]
    assert last["event"] == "access_denied" and last["actor"] == "analyst"
    assert last["role"] == "gl_analyst" and last["details"]["permission"] == "users.manage"


def test_self_approval_is_blocked_and_logged(erp, audit, fee_proposal):
    entry, _ = erp.propose_entry("boss", fee_proposal, "k1")
    with pytest.raises(SegregationOfDutiesError):
        erp.approve("boss", entry.entry_id)
    last = audit.records()[-1]
    assert last["event"] == "sod_blocked" and last["details"]["entry_id"] == entry.entry_id


def test_auditor_role_can_read_but_not_write(erp, fee_proposal):
    erp.set_role("it", "ext", "auditor")
    assert erp.accounts("ext")
    with pytest.raises(PermissionDenied):
        erp.propose_entry("ext", fee_proposal, "k1")


def test_auditor_report_lists_decisions_and_attempts(erp, audit, fee_proposal, tmp_path):
    audit.append(datetime(2026, 11, 30), "agent", "model_reply", role="ai_agent", tokens=10)
    entry, _ = erp.propose_entry("agent", fee_proposal, "k1")
    with pytest.raises(PermissionDenied):
        erp.approve("agent", entry.entry_id)
    erp.set_role("it", "ext", "auditor")

    path = tmp_path / "report.csv"
    rows = write_auditor_report(audit.records(), path)
    with path.open(newline="", encoding="utf-8") as handle:
        read = list(csv.DictReader(handle))
    assert list(read[0].keys()) == REPORT_COLUMNS
    assert rows == len(read) == 2
    assert [r["event"] for r in read] == ["access_denied", "role_changed"]
    assert "lacks journal.approve" in read[0]["detail"]


def test_verify_file_reports_missing_and_tampered_logs(erp, audit, tmp_path):
    erp.set_role("it", "ext", "auditor")
    erp.set_role("it", "ext2", "auditor")
    assert verify_file(audit.path)[0] is True

    lines = audit.path.read_text(encoding="utf-8").splitlines()
    record = json.loads(lines[0])
    record["role"] = "controller"
    lines[0] = json.dumps(record)
    audit.path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    assert verify_file(audit.path)[0] is False
    assert verify_file(tmp_path / "nope.jsonl") == (False, "file not found")
