"""The printed model cost is a calculation, so it lives in core and is tested."""
from decimal import Decimal

import pytest

from core.cost import estimate_run_cost_usd


def test_no_calls_costs_nothing():
    assert estimate_run_cost_usd([]) == Decimal("0.00")


def test_one_haiku_call_uses_the_budget_token_totals():
    # 300,000 input at $0.10 / million and 40,000 output at $0.50 / million.
    assert estimate_run_cost_usd(["claude-haiku-5-5"]) == Decimal("0.05")


def test_swing_mix_is_one_dollar_and_sixty_seven_cents():
    """Four Opus calls and two Sonnet calls, tokens split evenly.

    Input: 300,000 tokens. Four Opus calls at $4 and two Sonnet calls at $2
    per million is $1.00. Output: 40,000 tokens at $20 and $10 is $0.666...,
    which rounds to $0.67. Together that is $1.67.
    """
    models = ["claude-opus-5-5"] * 4 + ["claude-sonnet-5-5"] * 2
    assert estimate_run_cost_usd(models) == Decimal("1.67")


def test_unknown_model_has_no_price():
    with pytest.raises(ValueError, match="no price"):
        estimate_run_cost_usd(["claude-unknown"])
