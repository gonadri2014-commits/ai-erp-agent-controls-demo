"""Model clients. The mock runs offline; the Anthropic client is optional.

Any provider can be plugged in by implementing `ModelClient.complete`.
The agent never trusts the text that comes back: it is validated in agent.py.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from typing import Protocol

from .models import CASH_ACCOUNT, SUSPENSE_ACCOUNT, BankLine

SYSTEM_PROMPT = (
    "You classify one bank statement line into a journal entry. "
    "Use only accounts from the chart of accounts provided. "
    "The amount must equal the absolute value of the bank line. "
    "If you are not sure, say so with a low confidence instead of guessing. "
    'Reply with JSON only: {"debit_account": str, "credit_account": str, '
    '"amount": str, "memo": str, "rationale": str, "confidence": number between 0 and 1}.'
)


@dataclass(frozen=True)
class ModelReply:
    text: str
    input_tokens: int
    output_tokens: int


class ModelClient(Protocol):
    name: str

    def complete(self, line: BankLine, accounts: dict[str, str]) -> ModelReply: ...


def build_user_prompt(line: BankLine, accounts: dict[str, str]) -> str:
    chart = "\n".join(f"{code} {name}" for code, name in sorted(accounts.items()))
    return (
        f"Chart of accounts:\n{chart}\n\n"
        f"Bank line {line.line_id} on {line.value_date.isoformat()}: "
        f'"{line.description}", amount {line.amount} {line.currency} '
        f"(positive = money in, negative = money out). Cash account is {CASH_ACCOUNT}."
    )


def _estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4)


class MockModel:
    """Deterministic stand-in for a language model, driven by keywords.

    It behaves like a cautious model: unknown descriptions come back with low
    confidence and a suspense account, so the agent sends them to a person.
    """

    name = "mock"

    RULES: list[tuple[str, str, str, float, str]] = [
        # (pattern, debit, credit, confidence, rationale); "CASH" is replaced by 1010
        (r"MAINTENANCE FEE|SERVICE CHARGE", "6100", "CASH", 0.97, "Recurring bank service charge."),
        (r"WIRE FEE", "6100", "CASH", 0.95, "Fee charged by the bank on an outgoing wire."),
        (r"INTEREST CREDIT", "CASH", "7100", 0.96, "Interest paid by the bank on the balance."),
        (r"ACH CREDIT .* INV-\d+", "CASH", "1200", 0.88, "Customer payment quoting an invoice number."),
        (r"PAYROLL", "2100", "CASH", 0.80, "Net pay debited by the payroll provider."),
        (r"FX ADJ", "7200", "CASH", 0.84, "Revaluation difference on the foreign currency account."),
        (r"LOAN", SUSPENSE_ACCOUNT, "CASH", 0.45,
         "Loan payment: the split between principal and interest is not on the bank line."),
    ]

    def complete(self, line: BankLine, accounts: dict[str, str]) -> ModelReply:
        prompt = SYSTEM_PROMPT + build_user_prompt(line, accounts)
        answer = {
            "debit_account": SUSPENSE_ACCOUNT if line.amount < 0 else CASH_ACCOUNT,
            "credit_account": CASH_ACCOUNT if line.amount < 0 else SUSPENSE_ACCOUNT,
            "amount": str(abs(line.amount)),
            "memo": line.description,
            "rationale": "The description does not identify the counterparty or the purpose.",
            "confidence": 0.30,
        }
        for pattern, debit, credit, confidence, rationale in self.RULES:
            if re.search(pattern, line.description, flags=re.IGNORECASE):
                answer.update(
                    debit_account=CASH_ACCOUNT if debit == "CASH" else debit,
                    credit_account=CASH_ACCOUNT if credit == "CASH" else credit,
                    rationale=rationale,
                    confidence=confidence,
                )
                break
        text = json.dumps(answer)
        return ModelReply(text, _estimate_tokens(prompt), _estimate_tokens(text))


class AnthropicModel:
    """Calls the Claude API through the official `anthropic` SDK.

    Needs `pip install anthropic`, credentials (`ant auth login` or the
    ANTHROPIC_API_KEY variable) and the model ID in LLM_MODEL.
    """

    name = "anthropic"

    def __init__(self, model: str | None = None, max_tokens: int = 1024) -> None:
        try:
            import anthropic
        except ImportError as exc:  # pragma: no cover - depends on the environment
            raise RuntimeError("Install the SDK first: pip install anthropic") from exc
        self.model = model or os.environ.get("LLM_MODEL", "")
        if not self.model:
            raise RuntimeError("Set LLM_MODEL to the Claude model ID you want to use.")
        self.max_tokens = max_tokens
        self._client = anthropic.Anthropic()

    def complete(self, line: BankLine, accounts: dict[str, str]) -> ModelReply:  # pragma: no cover
        response = self._client.messages.create(
            model=self.model,
            max_tokens=self.max_tokens,
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": build_user_prompt(line, accounts)}],
        )
        if response.stop_reason == "refusal":
            text = ""
        else:
            text = "".join(b.text for b in response.content if b.type == "text")
        return ModelReply(text, response.usage.input_tokens, response.usage.output_tokens)


def build_model(provider: str) -> ModelClient:
    if provider == "mock":
        return MockModel()
    if provider == "anthropic":
        return AnthropicModel()
    raise ValueError(f"Unknown provider: {provider} (use 'mock' or 'anthropic')")
