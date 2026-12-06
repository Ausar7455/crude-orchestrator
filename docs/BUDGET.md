# Budget options (estimates as of December 2026; recheck prices before buying)

| Item | Low (about $10-25/month) | Medium (about $50-120/month) |
|---|---|---|
| Data | Free only: EIA API, CFTC, FRED connector, JODI | Free sources + per-contract futures history when backtesting (Databento, pay-as-you-go historical) |
| Models | Claude Sonnet 5.5 for specialists, Claude Haiku 5.5 for routine steps, Claude Opus 5.5 only for the orchestrator's final ruling; 2 runs a week; batch where not urgent (50% off) | Claude Opus 5.5 for orchestrator and challenger, Sonnet 5.5 elsewhere; runs after every release plus the single-agent baseline |
| Computer | Your laptop, runs started by hand | Hostinger KVM 1 or 2 so scheduled runs happen unattended |
| Broker | None yet (forecasts only) | Interactive Brokers paper account; about $10/month futures data bundle when quotes are needed |

## Model prices used (per million tokens, input / output)
- Claude Opus 5.5: $4 / $20
- Claude Sonnet 5.5: $2 / $10
- Claude Haiku 5.5: $0.10 / $0.50

## Rough model cost per research run (an estimate, to be replaced by measured usage)
Assumes about 300,000 input and 40,000 output tokens across all agents per run.
- Low mix (mostly Sonnet and Haiku, one Opus ruling): about $1-1.50 per run;
  2 runs a week is roughly $10-15/month.
- Medium mix (Opus on two roles, more runs, baselines): roughly $40-90/month.
Measure real usage in the first two weeks and update this table.

## Cloud server (Hostinger, 24-month term, paid upfront)
- KVM 1 (1 vCPU, 4 GB RAM): $6.49/month intro, $11.99 renewal
- KVM 2 (2 vCPU, 8 GB RAM): $8.99/month intro, $14.99 renewal
KVM 1 is enough for this workload.

Coding tools (Cursor or Grok Build subscriptions) are separate and not included.
