from __future__ import annotations

import json
from decimal import Decimal

from erp_agent_demo.__main__ import main
from erp_agent_demo.agent import Outcome
from erp_agent_demo.llm import MockModel
from erp_agent_demo.models import EntryStatus
from erp_agent_demo.runner import run

from .conftest import SAMPLE


def test_full_run_on_sample_data(tmp_path):
    report = run(SAMPLE, tmp_path / "audit.jsonl", MockModel(), out=lambda _: None)

    outcomes = [r.outcome for r in report.results]
    assert outcomes.count(Outcome.PROPOSED) == 6
    assert outcomes.count(Outcome.MANUAL_REVIEW) == 2
    assert report.retry_result.outcome is Outcome.ALREADY_PROPOSED
    assert len(report.erp.entries()) == 6

    statuses = [e.status for e in report.erp.entries()]
    assert statuses.count(EntryStatus.POSTED) == 5
    assert statuses.count(EntryStatus.REJECTED) == 1

    assert report.balances["1010"] == Decimal("12689.57")
    assert sum(report.balances.values()) == 0

    assert report.erp_log_before_purge == 13 and report.erp_log_after_purge == 0
    assert report.audit_check == (True, "chain intact")
    assert report.audit_records == 28
    assert report.report_rows == 19
    assert report.erp.role_of("ext.auditor") == "auditor"


def test_command_line_runs(tmp_path, capsys):
    assert main(["--audit-log", str(tmp_path / "log.jsonl")]) == 0
    printed = capsys.readouterr().out
    assert "chain intact" in printed and "already_proposed" in printed
    assert (tmp_path / "auditor_report.csv").exists()


def test_verify_command_exit_codes(tmp_path, capsys):
    log = tmp_path / "log.jsonl"
    main(["--audit-log", str(log)])
    capsys.readouterr()
    assert main(["--verify", str(log)]) == 0
    assert "chain intact" in capsys.readouterr().out

    lines = log.read_text(encoding="utf-8").splitlines()
    record = json.loads(lines[3])
    record["actor"] = "someone.else"
    lines[3] = json.dumps(record)
    log.write_text("\n".join(lines) + "\n", encoding="utf-8")
    assert main(["--verify", str(log)]) == 1
    assert main(["--verify", str(tmp_path / "missing.jsonl")]) == 1
