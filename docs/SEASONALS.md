# Seasonal tendencies: how the orchestrator uses them

Analogy: a seasonal is the weather almanac. It says it usually rains in April.
It does not tell you whether to carry an umbrella today; the radar does.

## Rules
1. A seasonal is a base rate, handled by the base-rate agent (08). It sets the
   starting probability; it never passes the evidence gate by itself.
2. It must beat the drift baseline (most deferred crude contracts drift up, so
   "it rose 60% of the time" can be nothing).
3. It must hold up walk-forward: each year scored using only earlier years.
4. It needs a candidate mechanism the steward can check with current data.
5. Count how many windows were searched. Scan 150 windows and the best one will
   look strong by luck; the top of a scan is a hypothesis, not a finding.
6. Overlapping contract months are one test, not twelve.

## How to rerun the numbers
Put a per-contract daily history CSV in data/ (columns: contract_code,
contract_year, date, close) and ask Cursor: "Using core/seasonal.py, compute
window_returns, summarize and walk_forward for the windows in
config/seasonal_windows.yaml and print the results."
