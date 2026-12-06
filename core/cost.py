"""Estimated model cost for one research run.

The prices and the token totals are the December 2026 budget note. This is an
estimate for a full run, not a measured bill. A language model does not compute it.
"""
from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP

# USD per million tokens: input, then output.
PRICES = {
    "claude-opus-5-5": (Decimal("4"), Decimal("20")),
    "claude-sonnet-5-5": (Decimal("2"), Decimal("10")),
    "claude-haiku-5-5": (Decimal("0.10"), Decimal("0.50")),
}

# About 300,000 input tokens and 40,000 output tokens across one run.
ASSUMED_INPUT_TOKENS = 300_000
ASSUMED_OUTPUT_TOKENS = 40_000


def estimate_run_cost_usd(models: list[str]) -> Decimal:
    """Price one full run. The assumed tokens are split evenly across `models`."""
    if not models:
        return Decimal("0.00")
    shares = Decimal(len(models))
    each_input = Decimal(ASSUMED_INPUT_TOKENS) / shares
    each_output = Decimal(ASSUMED_OUTPUT_TOKENS) / shares
    total = Decimal(0)
    for model in models:
        try:
            price_in, price_out = PRICES[model]
        except KeyError:
            raise ValueError(f"no price for {model}") from None
        total += each_input * price_in / Decimal(1_000_000)
        total += each_output * price_out / Decimal(1_000_000)
    return total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
