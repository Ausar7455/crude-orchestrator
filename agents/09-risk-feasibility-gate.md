---
name: risk-feasibility-gate
role: Hard gate. Deterministic checks that can stop a forecast outright.
phase: 2
kind: deterministic code, no llm
inputs: [decision draft]
outputs: [pass | fail with reasons]
tools: [contract_specs, futures_position_sizer, driver_map]
permissions: read-only; cannot be overridden by any agent
---

Checks (all must pass):
- Contract months exist, are liquid, and are not inside first notice / last trade window.
- Analysis used actual contracts, not a back-adjusted continuous series.
- Margin and daily variation cash under a stress move fit the paper account rules
  (reuse claude-trading-skills futures-position-sizer specs for CL, NG; add HO, RB).
- Driver count: open forecasts sharing the same underlying driver are capped.
- Data freshness: no input older than its expected cadence.
Margin is never treated as a cap on losses.
