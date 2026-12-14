from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from erp_agent_demo.audit import AuditLog
from erp_agent_demo.clock import SimClock
from erp_agent_demo.cost import CostMeter
from erp_agent_demo.data import load_accounts
from erp_agent_demo.erp import SimulatedERP
from erp_agent_demo.models import BankLine, Proposal

SAMPLE = Path(__file__).resolve().parent.parent / "data" / "sample"


@pytest.fixture
def accounts() -> dict[str, str]:
    return load_accounts(SAMPLE / "chart_of_accounts.csv")


@pytest.fixture
def clock() -> SimClock:
    return SimClock(datetime(2026, 11, 30, 9, 0))


@pytest.fixture
def audit(tmp_path) -> AuditLog:
    return AuditLog(tmp_path / "audit.jsonl")


@pytest.fixture
def erp(accounts, clock, audit) -> SimulatedERP:
    users = {"agent": "ai_agent", "analyst": "gl_analyst", "boss": "controller", "it": "admin"}
    return SimulatedERP(accounts, users, clock, on_event=audit.event_hook(clock.now))


@pytest.fixture
def meter() -> CostMeter:
    return CostMeter()


@pytest.fixture
def fee_line() -> BankLine:
    return BankLine("B-1", date(2026, 11, 30), "MONTHLY ACCOUNT MAINTENANCE FEE", Decimal("-25.00"), "USD")


@pytest.fixture
def fee_proposal() -> Proposal:
    return Proposal("B-1", "6100", "1010", Decimal("25.00"), "fee", "bank fee", 0.95)
