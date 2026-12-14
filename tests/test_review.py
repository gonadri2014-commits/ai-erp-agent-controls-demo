from __future__ import annotations

from erp_agent_demo.models import EntryStatus
from erp_agent_demo.review import Decision, apply_decisions


def test_agent_cannot_approve_through_the_review_step(erp, audit, fee_proposal):
    entry, _ = erp.propose_entry("agent", fee_proposal, "k1")
    lines = apply_decisions(erp, audit, [Decision("B-1", "approve", "agent", "looks fine")])
    assert entry.status is EntryStatus.PROPOSED
    assert "blocked" in lines[0]
    last = audit.records()[-1]
    assert last["event"] == "access_denied" and last["role"] == "ai_agent"
    assert last["details"]["entry_id"] == entry.entry_id


def test_rejection_is_logged_with_its_reason(erp, audit, fee_proposal):
    erp.propose_entry("agent", fee_proposal, "k1")
    apply_decisions(erp, audit, [Decision("B-1", "reject", "analyst", "booked manually")])
    last = audit.records()[-1]
    assert last["event"] == "entry_rejected" and last["details"]["note"] == "booked manually"


def test_decision_without_a_proposal_is_reported(erp, audit):
    lines = apply_decisions(erp, audit, [Decision("B-404", "approve", "analyst")])
    assert lines == ["B-404: no proposal to review"]
