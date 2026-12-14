from __future__ import annotations

import json
from datetime import date
from decimal import Decimal

import pytest

from erp_agent_demo.agent import BookkeepingAgent, InvalidModelOutput, Outcome, parse_proposal
from erp_agent_demo.llm import MockModel, ModelReply
from erp_agent_demo.models import BankLine


class FixedModel:
    """Returns the same reply every time, to test how the agent handles it."""

    name = "fixed"

    def __init__(self, reply: dict | str) -> None:
        self.text = reply if isinstance(reply, str) else json.dumps(reply)

    def complete(self, line, accounts) -> ModelReply:
        return ModelReply(self.text, 100, 20)


GOOD = {"debit_account": "6100", "credit_account": "1010", "amount": "25.00",
        "memo": "fee", "rationale": "bank fee", "confidence": 0.9}


def _agent(model, erp, audit, meter):
    return BookkeepingAgent(model, erp, audit, meter, user="agent")


def test_valid_reply_becomes_a_proposal(fee_line, accounts):
    proposal = parse_proposal(json.dumps(GOOD), fee_line, accounts)
    assert proposal.amount == Decimal("25.00") and proposal.debit_account == "6100"


@pytest.mark.parametrize(
    "change, message",
    [
        ({"debit_account": "9999"}, "not in the chart"),
        ({"amount": "250.00"}, "differs from the bank line"),
        ({"debit_account": "1010", "credit_account": "6100"}, "wrong direction"),
        ({"debit_account": "6100", "credit_account": "7100"}, "cash account"),
        ({"confidence": 3}, "between 0 and 1"),
        ({"amount": "abc"}, "not a number"),
    ],
)
def test_bad_replies_are_refused(fee_line, accounts, change, message):
    with pytest.raises(InvalidModelOutput, match=message):
        parse_proposal(json.dumps({**GOOD, **change}), fee_line, accounts)


def test_non_json_reply_is_refused(fee_line, accounts):
    with pytest.raises(InvalidModelOutput, match="not valid JSON"):
        parse_proposal("Sure! Here is the entry...", fee_line, accounts)


def test_invalid_reply_goes_to_a_person_and_writes_nothing(erp, audit, meter, fee_line):
    result = _agent(FixedModel({**GOOD, "amount": "2500"}), erp, audit, meter).process(fee_line)
    assert result.outcome is Outcome.MANUAL_REVIEW
    assert erp.entries() == []
    assert audit.records()[-1]["event"] == "sent_to_manual_review"


def test_low_confidence_goes_to_a_person(erp, audit, meter, fee_line):
    result = _agent(FixedModel({**GOOD, "confidence": 0.4}), erp, audit, meter).process(fee_line)
    assert result.outcome is Outcome.MANUAL_REVIEW
    assert erp.entries() == []


def test_retry_does_not_duplicate(erp, audit, meter, fee_line):
    agent = _agent(MockModel(), erp, audit, meter)
    first = agent.process(fee_line)
    second = agent.process(fee_line)
    assert first.outcome is Outcome.PROPOSED
    assert second.outcome is Outcome.ALREADY_PROPOSED
    assert second.entry.entry_id == first.entry.entry_id
    assert len(erp.entries()) == 1
    assert [r["event"] for r in audit.records()].count("duplicate_prevented") == 1


def test_every_step_is_logged_and_metered(erp, audit, meter, fee_line):
    _agent(MockModel(), erp, audit, meter).process(fee_line)
    events = [r["event"] for r in audit.records()]
    assert events == ["model_reply", "entry_proposed"]
    assert meter.model_calls == 1 and meter.erp_calls == 2
    assert meter.erp_credits == Decimal("0.2")


def test_unknown_description_is_not_guessed(erp, audit, meter):
    line = BankLine("B-7", date(2026, 11, 29), "TRANSFER OUT REF 88412", Decimal("-2000"), "USD")
    result = _agent(MockModel(), erp, audit, meter).process(line)
    assert result.outcome is Outcome.MANUAL_REVIEW


def test_json_inside_a_code_fence_is_accepted(fee_line, accounts):
    text = "```json\n" + json.dumps(GOOD) + "\n```"
    assert parse_proposal(text, fee_line, accounts).debit_account == "6100"


def test_true_is_not_a_confidence(fee_line, accounts):
    with pytest.raises(InvalidModelOutput, match="not a number"):
        parse_proposal(json.dumps({**GOOD, "confidence": True}), fee_line, accounts)
