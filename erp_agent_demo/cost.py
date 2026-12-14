"""Cost per call: model tokens and ERP tool calls, tracked separately."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal


@dataclass
class CostMeter:
    """Accumulates what each run consumes.

    Prices are inputs, not constants: model prices change, and ERP vendors
    meter their MCP servers in their own units (for example credits per call).
    """

    input_usd_per_mtok: Decimal = Decimal("0")
    output_usd_per_mtok: Decimal = Decimal("0")
    erp_credits_per_call: Decimal = Decimal("0.1")

    model_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    erp_calls: int = 0

    def add_model_call(self, input_tokens: int, output_tokens: int) -> None:
        self.model_calls += 1
        self.input_tokens += input_tokens
        self.output_tokens += output_tokens

    def add_erp_call(self) -> None:
        self.erp_calls += 1

    @property
    def model_usd(self) -> Decimal:
        per_tok_in = self.input_usd_per_mtok / Decimal(1_000_000)
        per_tok_out = self.output_usd_per_mtok / Decimal(1_000_000)
        return self.input_tokens * per_tok_in + self.output_tokens * per_tok_out

    @property
    def erp_credits(self) -> Decimal:
        return self.erp_calls * self.erp_credits_per_call

    def summary(self) -> dict[str, str | int]:
        return {
            "model_calls": self.model_calls,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "model_cost_usd": f"{self.model_usd:.4f}",
            "erp_calls": self.erp_calls,
            "erp_credits": f"{self.erp_credits:.1f}",
        }
