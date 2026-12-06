---
name: base-rate
role: Quant validator. Produces the no-skill baselines every forecast must beat.
phase: 2
kind: deterministic code, no llm
inputs: [forecast (draft), evidence_record_batch]
outputs: [baseline probabilities, validation report]
tools: [daily_settlements, bootstrap, walk_forward]
permissions: read-only
---

For each draft forecast event, compute:
1. Historical frequency of the same event over the trailing 3 years (point-in-time).
2. A bootstrap probability from the contract's own daily changes (adapt the
   day-trader-skill trader-timemachine method from 5-minute intraday bars to daily
   settlements and the forecast's own window: 2-10 days for swing, 17-120 days for position).
3. "No change" for numeric forecasts.
4. For position forecasts, the seasonal window rate from config/seasonal_windows.yaml
   (core/seasonal.py), compared against the drift baseline for that holding length.
Also run walk-forward validation for any proposed rule, with multiple-testing
records (every rule tried is logged, including rejected ones).
