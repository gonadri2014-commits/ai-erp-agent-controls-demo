from __future__ import annotations

from decimal import Decimal

from erp_agent_demo.cost import CostMeter


def test_cost_per_call():
    meter = CostMeter(Decimal("3"), Decimal("15"), Decimal("0.1"))
    meter.add_model_call(1_000_000, 100_000)
    meter.add_erp_call()
    meter.add_erp_call()
    assert meter.model_usd == Decimal("4.5")
    assert meter.erp_credits == Decimal("0.2")
    assert meter.summary()["model_cost_usd"] == "4.5000"
