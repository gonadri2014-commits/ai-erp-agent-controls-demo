from __future__ import annotations

from decimal import Decimal

import pytest

from erp_agent_demo.erp import InvalidEntry, PermissionDenied, SegregationOfDutiesError
from erp_agent_demo.models import EntryStatus, Proposal


def test_agent_can_propose_but_not_approve(erp, fee_proposal):
    entry, created = erp.propose_entry("agent", fee_proposal, "k1")
    assert created and entry.status is EntryStatus.PROPOSED
    with pytest.raises(PermissionDenied):
        erp.approve("agent", entry.entry_id)


def test_analyst_cannot_propose(erp, fee_proposal):
    with pytest.raises(PermissionDenied):
        erp.propose_entry("analyst", fee_proposal, "k1")


def test_unknown_user_has_no_access(erp):
    with pytest.raises(PermissionDenied):
        erp.accounts("someone.else")


def test_same_user_cannot_propose_and_approve(erp, fee_proposal):
    entry, _ = erp.propose_entry("boss", fee_proposal, "k1")
    with pytest.raises(SegregationOfDutiesError):
        erp.approve("boss", entry.entry_id)


def test_approved_entry_is_posted_and_balanced(erp, fee_proposal):
    entry, _ = erp.propose_entry("agent", fee_proposal, "k1")
    erp.approve("analyst", entry.entry_id)
    balances = erp.balances()
    assert balances == {"6100": Decimal("25.00"), "1010": Decimal("-25.00")}
    assert sum(balances.values()) == 0


def test_rejected_entry_never_reaches_the_ledger(erp, fee_proposal):
    entry, _ = erp.propose_entry("agent", fee_proposal, "k1")
    erp.reject("analyst", entry.entry_id, "duplicate of a manual entry")
    assert entry.status is EntryStatus.REJECTED
    assert erp.balances() == {}


def test_rejection_needs_a_reason(erp, fee_proposal):
    entry, _ = erp.propose_entry("agent", fee_proposal, "k1")
    with pytest.raises(InvalidEntry):
        erp.reject("analyst", entry.entry_id, "  ")


def test_decided_entry_cannot_be_decided_again(erp, fee_proposal):
    entry, _ = erp.propose_entry("agent", fee_proposal, "k1")
    erp.approve("analyst", entry.entry_id)
    with pytest.raises(InvalidEntry):
        erp.reject("analyst", entry.entry_id, "changed my mind")


def test_same_idempotency_key_does_not_duplicate(erp, fee_proposal):
    first, created_first = erp.propose_entry("agent", fee_proposal, "k1")
    second, created_second = erp.propose_entry("agent", fee_proposal, "k1")
    assert created_first and not created_second
    assert first.entry_id == second.entry_id
    assert len(erp.entries()) == 1


@pytest.mark.parametrize(
    "debit, credit, amount",
    [("9999", "1010", "1"), ("1010", "1010", "1"), ("6100", "1010", "0")],
)
def test_erp_rejects_invalid_entries(erp, debit, credit, amount):
    proposal = Proposal("B-9", debit, credit, Decimal(amount), "m", "r", 0.9)
    with pytest.raises(InvalidEntry):
        erp.propose_entry("agent", proposal, "k9")


def test_execution_log_expires_after_retention(erp, clock, fee_proposal):
    erp.propose_entry("agent", fee_proposal, "k1")
    clock.advance(20)
    assert erp.execution_log.purge_expired() == 0
    clock.advance(2)
    assert erp.execution_log.purge_expired() == 1
    assert len(erp.execution_log) == 0
