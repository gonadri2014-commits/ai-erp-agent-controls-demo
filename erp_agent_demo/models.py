"""Plain data objects shared by the ERP, the agent and the audit log."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import Enum

CASH_ACCOUNT = "1010"  # the bank account every bank line moves
SUSPENSE_ACCOUNT = "1999"  # where unclear items would park; the agent never proposes it


@dataclass(frozen=True)
class BankLine:
    """One unbooked line from the bank statement."""

    line_id: str
    value_date: date
    description: str
    amount: Decimal  # positive = money in, negative = money out
    currency: str


@dataclass(frozen=True)
class Proposal:
    """A journal entry suggested by the model, already validated."""

    source_ref: str
    debit_account: str
    credit_account: str
    amount: Decimal
    memo: str
    rationale: str
    confidence: float


class EntryStatus(str, Enum):
    PROPOSED = "proposed"
    POSTED = "posted"
    REJECTED = "rejected"


@dataclass
class JournalEntry:
    """A journal entry inside the simulated ERP."""

    entry_id: str
    source_ref: str
    idempotency_key: str
    debit_account: str
    credit_account: str
    amount: Decimal
    memo: str
    proposed_by: str
    proposed_at: datetime
    status: EntryStatus = EntryStatus.PROPOSED
    decided_by: str | None = None
    decided_at: datetime | None = None
    decision_note: str = ""
    history: list[str] = field(default_factory=list)
