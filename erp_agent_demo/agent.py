"""The bookkeeping agent: asks the model, checks the answer, proposes the entry.

It works under its own ERP user with the `ai_agent` role, so it can propose
but never post. Every step is written to the external audit log.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from enum import Enum

from .audit import AuditLog
from .cost import CostMeter
from .erp import SimulatedERP
from .idempotency import make_key
from .llm import ModelClient
from .models import CASH_ACCOUNT, SUSPENSE_ACCOUNT, BankLine, JournalEntry, Proposal

SOURCE_SYSTEM = "bank-statement"
ACTION = "propose-journal-entry"


class InvalidModelOutput(ValueError):
    """The model's reply cannot be turned into a safe proposal."""


class Outcome(str, Enum):
    PROPOSED = "proposed"
    ALREADY_PROPOSED = "already_proposed"
    MANUAL_REVIEW = "manual_review"


@dataclass(frozen=True)
class LineResult:
    line_id: str
    outcome: Outcome
    entry: JournalEntry | None = None
    reason: str = ""


def _strip_code_fence(text: str) -> str:
    """Models sometimes wrap JSON in a ```json fence. Accept that, nothing more."""
    match = re.fullmatch(r"\s*```(?:json)?\s*(.*?)\s*```\s*", text, flags=re.DOTALL)
    return match.group(1) if match else text


def parse_proposal(text: str, line: BankLine, accounts: dict[str, str]) -> Proposal:
    """Turn the model's JSON into a Proposal, or raise InvalidModelOutput."""
    try:
        data = json.loads(_strip_code_fence(text))
    except json.JSONDecodeError as exc:
        raise InvalidModelOutput("reply is not valid JSON") from exc
    if not isinstance(data, dict):
        raise InvalidModelOutput("reply is not a JSON object")

    required = ("debit_account", "credit_account", "amount", "memo", "rationale", "confidence")
    missing = [k for k in required if k not in data]
    if missing:
        raise InvalidModelOutput(f"missing fields: {', '.join(missing)}")

    debit, credit = str(data["debit_account"]), str(data["credit_account"])
    for account in (debit, credit):
        if account not in accounts:
            raise InvalidModelOutput(f"account {account} is not in the chart of accounts")
    if debit == credit:
        raise InvalidModelOutput("debit and credit accounts are the same")
    if CASH_ACCOUNT not in (debit, credit):
        raise InvalidModelOutput(f"a bank line must hit the cash account {CASH_ACCOUNT}")
    cash_side = "debit" if debit == CASH_ACCOUNT else "credit"
    if (line.amount > 0) != (cash_side == "debit"):
        raise InvalidModelOutput("cash moves in the wrong direction for this bank line")

    try:
        amount = Decimal(str(data["amount"]))
    except InvalidOperation as exc:
        raise InvalidModelOutput("amount is not a number") from exc
    if amount != abs(line.amount):
        raise InvalidModelOutput(f"amount {amount} differs from the bank line {abs(line.amount)}")

    if isinstance(data["confidence"], bool):
        raise InvalidModelOutput("confidence is not a number")
    try:
        confidence = float(data["confidence"])
    except (TypeError, ValueError) as exc:
        raise InvalidModelOutput("confidence is not a number") from exc
    if not 0.0 <= confidence <= 1.0:
        raise InvalidModelOutput("confidence must be between 0 and 1")

    return Proposal(
        source_ref=line.line_id,
        debit_account=debit,
        credit_account=credit,
        amount=amount,
        memo=str(data["memo"])[:200],
        rationale=str(data["rationale"])[:500],
        confidence=confidence,
    )


class BookkeepingAgent:
    def __init__(
        self,
        model: ModelClient,
        erp: SimulatedERP,
        audit: AuditLog,
        meter: CostMeter,
        user: str = "agent.bank-recon",
        min_confidence: float = 0.75,
    ) -> None:
        self.model = model
        self.erp = erp
        self.audit = audit
        self.meter = meter
        self.user = user
        self.min_confidence = min_confidence

    def process(self, line: BankLine) -> LineResult:
        now = self.erp.clock.now
        key = make_key(SOURCE_SYSTEM, line.line_id, ACTION)

        accounts = self.erp.accounts(self.user)
        self.meter.add_erp_call()

        reply = self.model.complete(line, accounts)
        self.meter.add_model_call(reply.input_tokens, reply.output_tokens)
        self.audit.append(
            now(), self.user, "model_reply", role=self.erp.role_of(self.user),
            line_id=line.line_id, model=self.model.name, reply=reply.text,
            input_tokens=reply.input_tokens, output_tokens=reply.output_tokens,
        )

        try:
            proposal = parse_proposal(reply.text, line, accounts)
        except InvalidModelOutput as exc:
            return self._to_manual(line, f"invalid model output: {exc}")

        if proposal.confidence < self.min_confidence or SUSPENSE_ACCOUNT in (
            proposal.debit_account, proposal.credit_account
        ):
            return self._to_manual(
                line, f"low confidence ({proposal.confidence:.2f}): {proposal.rationale}"
            )

        entry, created = self.erp.propose_entry(self.user, proposal, key)
        self.meter.add_erp_call()
        self.audit.append(
            now(), self.user, "entry_proposed" if created else "duplicate_prevented",
            role=self.erp.role_of(self.user),
            line_id=line.line_id, entry_id=entry.entry_id, idempotency_key=key,
            debit=proposal.debit_account, credit=proposal.credit_account,
            amount=proposal.amount, rationale=proposal.rationale,
            confidence=proposal.confidence,
        )
        return LineResult(
            line.line_id, Outcome.PROPOSED if created else Outcome.ALREADY_PROPOSED, entry
        )

    def _to_manual(self, line: BankLine, reason: str) -> LineResult:
        self.audit.append(
            self.erp.clock.now(), self.user, "sent_to_manual_review",
            role=self.erp.role_of(self.user),
            line_id=line.line_id, reason=reason,
        )
        return LineResult(line.line_id, Outcome.MANUAL_REVIEW, reason=reason)
