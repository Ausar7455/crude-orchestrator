# Two horizons: swing and position

Analogy: the swing track reads the weather; the position track reads the climate.
Same team, different questions, separate scorecards.

| | Swing | Position |
|---|---|---|
| Length | 2 to 10 calendar days | 17 to 120 calendar days |
| What it forecasts | Fast links: calendar spreads, Brent-WTI, cracks, next EIA weekly print | Slow links: inventory trend, curve shape, freight-driven regional spreads, seasonal windows |
| Resolved by | EIA weekly report, CFTC report, daily settlement | Monthly releases (EIA STEO, Petroleum Supply Monthly), OPEC+ meetings, a named settlement date |
| Role of the fragmentation thesis | Context | Main driver |
| Role of seasonals | None so far (no short window passed) | Base-rate prior (config/seasonal_windows.yaml) |
| Resolved forecasts per year (rough) | 50 to 100 | 6 to 15 |
| Time to 30 resolved forecasts | About 3 to 6 months | About 2 to 4 years if forecasts must not overlap |

## Rules for the position track
1. Score it separately. Never pool swing and position Brier scores.
2. Overlapping forecasts on the same contract are not independent. Count at most
   one new position forecast per mechanism per month.
3. Name a contract that is still trading on the resolution date (no expiry inside
   the window). Roll handling is code, not judgment.
4. Expect much larger swings against you. The Dec 18 to Mar 7 seasonal window
   lost 46% in its worst year; the gate must reject positions where the
   historical worst case breaks the risk budget.
5. Re-check the thesis at each monthly release. New evidence produces a new
   forecast record; the original is never edited.
6. Because 30 resolved forecasts takes years, also score position forecasts at
   interim checkpoints (for example, direction at day 30 and day 60) as
   separately labelled records.
