"""Runs the whole circuit on the sample data and prints what happened."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import datetime, time
from decimal import Decimal
from pathlib import Path
from typing import Callable

from .agent import BookkeepingAgent, LineResult, Outcome
from .audit import AuditLog, write_auditor_report
from .clock import SimClock
from .cost import CostMeter
from .data import load_accounts, load_bank_lines, load_decisions, load_users
from .erp import ROLES, PermissionDenied, SegregationOfDutiesError, SimulatedERP
from .llm import ModelClient
from .review import apply_decisions

AGENT_USER = "agent.bank-recon"
ADMIN_USER = "it.admin"
NEW_AUDITOR = "ext.auditor"


@dataclass
class RunReport:
    results: list[LineResult]
    retry_result: LineResult | None
    decisions: list[str]
    balances: dict[str, Decimal]
    erp_log_before_purge: int
    erp_log_after_purge: int
    audit_records: int
    audit_check: tuple[bool, str]
    report_rows: int
    cost: dict[str, str | int]
    erp: SimulatedERP = field(repr=False)


def _env_decimal(name: str, default: str) -> Decimal:
    return Decimal(os.environ.get(name, default))


def run(
    data_dir: Path,
    audit_path: Path,
    model: ModelClient,
    report_path: Path | None = None,
    out: Callable[[str], None] = print,
    days_until_audit: int = 30,
) -> RunReport:
    accounts = load_accounts(data_dir / "chart_of_accounts.csv")
    users = load_users(data_dir / "users.csv")
    lines = load_bank_lines(data_dir / "bank_lines.csv")
    decisions = load_decisions(data_dir / "analyst_decisions.csv")

    if not lines:
        raise ValueError(f"No bank lines found in {data_dir}")
    clock = SimClock(datetime.combine(max(b.value_date for b in lines), time(9, 0)))
    audit = AuditLog(audit_path)
    erp = SimulatedERP(accounts, users, clock, on_event=audit.event_hook(clock.now))
    report_path = report_path or audit_path.with_name("auditor_report.csv")
    meter = CostMeter(
        input_usd_per_mtok=_env_decimal("MODEL_INPUT_USD_PER_MTOK", "0"),
        output_usd_per_mtok=_env_decimal("MODEL_OUTPUT_USD_PER_MTOK", "0"),
        erp_credits_per_call=_env_decimal("ERP_CREDITS_PER_CALL", "0.1"),
    )
    agent = BookkeepingAgent(model, erp, audit, meter, user=AGENT_USER)

    audit.append(clock.now(), "system", "access_snapshot", users=dict(erp.users))
    out("1. Users and roles at the start (recorded in the audit log)")
    for user, role in erp.users.items():
        out(f"   {user:<18} {role:<11} {', '.join(sorted(ROLES[role]))}")

    out(f"\n2. The agent reads {len(lines)} unbooked bank lines (model: {model.name})")
    results = [agent.process(line) for line in lines]
    for line, r in zip(lines, results):
        if r.outcome is Outcome.PROPOSED and r.entry:
            e = r.entry
            out(f"   {line.line_id}  {line.amount:>12,.2f}  proposed {e.entry_id}: "
                f"Dr {e.debit_account} / Cr {e.credit_account}")
        else:
            out(f"   {line.line_id}  {line.amount:>12,.2f}  to manual review: {r.reason}")

    out(f"\n3. A network error makes the agent run {lines[0].line_id} again")
    retry = agent.process(lines[0])
    entry_id = retry.entry.entry_id if retry.entry else "-"
    out(f"   {lines[0].line_id}: {retry.outcome.value} as {entry_id}, "
        f"entries in the ERP: {len(erp.entries())}")

    out("\n4. The analyst reviews the proposals")
    decision_lines = apply_decisions(erp, audit, decisions)
    for d in decision_lines:
        out(f"   {d}")

    out("\n5. Access controls at work")
    first_entry = erp.entries()[0].entry_id
    try:
        erp.approve(AGENT_USER, first_entry)
    except PermissionDenied as exc:
        out(f"   {AGENT_USER} tries to approve {first_entry}: denied, {exc}")
    try:
        erp.set_role(ADMIN_USER, ADMIN_USER, "gl_analyst")
    except SegregationOfDutiesError as exc:
        out(f"   {ADMIN_USER} tries to make itself an approver: denied, {exc}")
    erp.set_role(ADMIN_USER, NEW_AUDITOR, "auditor")
    out(f"   {ADMIN_USER} gives {NEW_AUDITOR} the read-only auditor role: done")

    balances = erp.balances()
    out("\n6. Posted balances (debit positive)")
    for account in sorted(balances):
        out(f"   {account} {accounts[account]:<28} {balances[account]:>12,.2f}")

    out(f"\n7. {days_until_audit} days later, when the auditors ask")
    before = len(erp.execution_log)
    clock.advance(days_until_audit)
    erp.execution_log.purge_expired()
    after = len(erp.execution_log)
    check = audit.verify()
    records = audit.records()
    n_audit = len(records)
    rows = write_auditor_report(records, report_path)
    events = [r["event"] for r in records]
    out(f"   ERP execution log ({erp.execution_log.retention_days}-day retention): "
        f"{before} records, now {after}")
    out(f"   External audit log: {n_audit} records, {check[1]}")
    out(f"   Auditor report: {rows} rows (approvals {events.count('entry_approved')}, "
        f"rejections {events.count('entry_rejected')}, "
        f"denied attempts {events.count('access_denied') + events.count('sod_blocked')}, "
        f"access changes {events.count('role_changed')})")

    cost = meter.summary()
    out("\n8. What the run consumed")
    out(f"   Model calls: {cost['model_calls']} ({cost['input_tokens']} input tokens, "
        f"{cost['output_tokens']} output tokens), model cost USD {cost['model_cost_usd']}")
    out(f"   ERP calls: {cost['erp_calls']}, ERP credits: {cost['erp_credits']}")

    return RunReport(results, retry, decision_lines, balances, before, after,
                     n_audit, check, rows, cost, erp)
