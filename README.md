# crude-orchestrator

An open-source research orchestrator for crude oil futures. A small team of AI
agents follows cause and effect (constraints, incentives, physical flows) instead
of headlines, writes dated probability forecasts, and keeps score on itself.

**Research and education only.** It does not place trades or give investment advice.

## The idea in one line
When trust between countries falls, they pay for security and redundancy instead of
efficiency. That shows up first in regional prices, freight, inventories and spreads,
and this system tries to measure it before and after the market does.

## How it decides
Verified evidence -> mechanism -> gap versus market expectations -> testable
hypothesis -> independent challenge -> risk and feasibility gate -> decision.
Three hard gates can stop an idea; a persuasive story cannot outvote a failed gate.
Decisions: rejected, insufficient evidence, monitor, or ready for paper evaluation.

## Scope (v0.1)
- Markets: WTI crude (CL), heating oil (HO), gasoline (RBOB); Brent as reference
- Two horizons, scored separately (see [docs/HORIZONS.md](docs/HORIZONS.md)):
  - Swing, 2 to 10 days: fast links, tied to weekly releases (EIA weekly, CFTC)
  - Position, 17 to 120 days: the structural thesis and seasonal windows, tied to monthly releases
- Data: free official sources (EIA, CFTC, FRED, JODI)
- Score: Brier score versus a base-rate baseline and a single-agent baseline

## What is here
| Folder | Contents |
|---|---|
| agents/ | 10 agent specs in 3 build phases |
| contracts/ | JSON Schemas for every message between agents |
| config/ | Data sources by priority and cost |
| core/ | Tested calculations: spreads, 3-2-1 crack, oil balance check, Brier score, point-in-time filter |
| docs/ | Getting started (no coding experience needed) and budget options |

Start with [docs/GETTING_STARTED.md](docs/GETTING_STARTED.md).

## Seasonal tendencies
config/seasonal_windows.yaml lists calendar windows as base-rate priors; see docs/SEASONALS.md.
When a run is stuck on cause and effect, it prints a question to put to the Ask Ray
chatbot; see [docs/ASK_RAY.md](docs/ASK_RAY.md).

## Status
v0.1: design, contracts and core calculations. Data fetchers and agent runs are next.

## License
MIT
