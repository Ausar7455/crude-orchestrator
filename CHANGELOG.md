# Changelog

## 0.1.0 - 2026-12-06
- Agent specs (10 agents, 3 phases), JSON Schemas for all messages, data source list.
- core/calcs.py with tests: calendar spread, generic spread, 3-2-1 crack, oil balance
  residual, Brier score, point-in-time filter.
- Beginner guide and budget options.

## 0.2.0 - 2026-12-06
- core/seasonal.py with tests: window returns per contract, summary, walk-forward
  Brier, binomial luck check.
- config/seasonal_windows.yaml: spring long window (candidate), early-December
  short (retired). docs/SEASONALS.md.

## 0.3.0 - 2026-12-06
- Second forecast track: position (17-120 calendar days) alongside swing (2-10).
  forecast.schema.json requires `track` and enforces each track's range (tests added).
- Orchestrator, mechanism and base-rate agents updated; docs/HORIZONS.md.
- Three position-track seasonal windows added as candidates.

## 0.4.0 - 2026-12-05
- steward/eia.py with tests: fetch weekly US crude stocks (PET.WCESTUS1.W) from
  the EIA API and emit evidence records. Publication time is the following
  Wednesday at 10:30 US Eastern; a caller can override that time when a holiday
  moves the release. The API key is never stored on a record.
- tzdata dependency so US Eastern time works on Windows as well as Linux.

## 0.5.0 - 2026-12-05
- steward/cftc.py with tests: fetch CFTC disaggregated futures-only positions for
  NYMEX WTI (contract 067651) and emit one evidence record per published
  position. Publication time is the Friday 15:30 US Eastern after the Tuesday
  report date, with an override when a holiday moves the release.

## 0.6.0 - 2026-12-05
- store/sqlite.py with tests: append-only SQLite file for evidence, events, and
  forecasts. The database rejects updates and deletes. An event status change
  is a new snapshot that keeps the earlier history and adds to it.

## 0.7.0 - 2026-12-05
- run/weekly.py with tests: one weekly run of agents 01-06. The steward sends
  only evidence published by the cutoff. The challenger answers before seeing
  the mechanism contract. Gates in core/gates.py can stop a forecast. The
  evaluator's Brier score comes from core/calcs.py. Model calls go through the
  Anthropic Python SDK, with the key read from ANTHROPIC_API_KEY.

## 0.5.0 - 2026-12-06
- core/gateway.py: single network door (allowlist, HTTPS, evaluator plug-in for
  PHYLAX-NOUS, response quarantine, redacted audit log). Tests.
- security/skills: 5 vendored skills from Anthropic-Cybersecurity-Skills (Apache-2.0);
  security/reviews template; .cursor/rules/security.mdc; review-file test.
- tests/test_no_direct_network.py: build fails if any other file imports a
  network or LLM client. config/network_allowlist.yaml, docs/SECURITY_GATEWAY.md.
- steward/eia.py and steward/cftc.py now fetch through core.gateway; model calls in
  run/weekly.py go through core/llm.py (GuardedClient: evaluator check, reply
  screen, audit log). Audit log at store/audit.jsonl (not committed).

## Unreleased
- FRED REST API added to the gateway allowlist (fred_api, api.stlouisfed.org) with
  a security review; FRED_API_KEY slot in .env.example.
- steward/gdelt.py: daily news volume (GDELT DOC 2.0, free, no key) for five crude
  terms as evidence records; slow sequential calls with 429 backoff. gdelt_doc
  allowlisted with a security review. Challenger context only, never a trigger.
- Fix: run/weekly.py crashed when the mechanism contract carried a forecast,
  because evidence_contract.schema.json points at forecast.schema.json by name
  and the checker tried to fetch that name as a web address. All schemas in
  contracts/ are now loaded into a local registry, so references resolve from
  disk and never touch the network. Test added in tests/test_weekly.py.
- Fix: the mechanism specialist was told to "return an evidence contract" but
  never shown the schema, so it guessed field names and the contract was
  rejected (missing contract_id, facts, mechanism ...). run/weekly.py now adds
  the schemas each agent's reply is checked against to its system prompt:
  evidence_contract + forecast for mechanism-crude, forecast for the
  orchestrator. Test added in tests/test_weekly.py.
- Rejected model replies are saved. When the weekly run refuses a reply (not
  JSON, fails its schema, cites a record that is not public, a forecast that
  cannot be logged, a bad lesson card), it appends one JSON line to
  store/rejected_replies.jsonl with the run id, agent, reasons and the reply as
  the model sent it. `python -m run` prints the path when that happens. The
  file is not committed. Tests in tests/test_weekly.py and tests/test_main.py.
- New schemas for the agent replies that had none: contracts/task.schema.json,
  expectations_note.schema.json, challenge.schema.json and
  orchestrator_decision.schema.json. Each agent is shown its schema, and the
  weekly run checks every reply against it. A reply that does not match is
  saved to store/rejected_replies.jsonl and the run stops with
  insufficient_evidence. Why: the live run on 2026-12-06 ended in "monitor"
  because the expectations agent was never told the gap goes in a field named
  `gap`. An empty or null `gap` is still valid and still means monitor.
  Tests in tests/test_reply_schemas.py and tests/test_weekly.py.
- Fix: with no expectations gap, the weekly run turned every decision into
  monitor, even a stricter insufficient_evidence or rejected. New
  core.gates.decision_without_gap: only ready_for_paper_evaluation is lowered
  to monitor; stricter decisions are kept. Tests in tests/test_gates.py and
  tests/test_weekly.py.
- steward/eia.py: new fetch_weekly_crude_balance. One request to EIA's weekly
  supply route (petroleum/sum/sndw) returns crude stocks plus the flows that
  move them: field production (WCRFPUS2), imports (WCRIMUS2), exports
  (WCREXUS2) and refinery crude input (WCRRIUS2), in thousand b/d. Four weeks by
  default, so the prior stock levels come too. Same Wednesday 10:30 ET
  publication time and the same checks as stocks (unit, Friday, blank value,
  not-yet-public); a rejection names its series. `python -m run` now uses it.
  fetch_weekly_crude_stocks is unchanged. Tests in tests/test_eia_steward.py.
- steward/eia.py: new fetch_daily_spot_prices for WTI Cushing (RWTC) and Brent
  (RBRTE) spot, USD/bbl, ten trading days by default. EIA's NYMEX futures
  series (RCLC1-4) ended on 2024-04-05, so EIA has no curve; spot gives the
  Brent-WTI spread and the price trend. EIA's posting schedule for spot could
  not be confirmed, so published_at is the time the value was first fetched.
  New fetch_eia_evidence joins the weekly balance and spot; `python -m run`
  uses it. Tests in tests/test_eia_steward.py.

## Unreleased
- The audit log now records each model call's stop_reason. A reply that stopped
  before finishing (for example stop_reason max_tokens) is rejected as
  "model reply was cut off (stop_reason: ...)" instead of "model did not return JSON".
- Each agent call now allows 16000 output tokens (was 8000). Current models
  think before answering and that thinking counts against the limit, so the
  mechanism agent's reply was being cut off.
- agents/03-mechanism-crude.md: the agent no longer does arithmetic (it has no
  calc tool in this run, AGENTS.md rule 2). It quotes record values, leaves
  calculations empty unless core/ supplied a result, and keeps the contract
  short. Every agent is asked for compact JSON, so replies fit the token limit.
- core/calcs.py: new weekly_crude_balance. From the EIA weekly records it
  computes, per week, the flow balance (production + imports - exports -
  refinery inputs, kb/d), the stock change that flow implies, the reported
  stock change, and what the flows do not explain. Tests in
  tests/test_crude_balance.py. The weekly runner sends these results to every
  agent as `calculations`, and every agent is told to quote them and not to do
  arithmetic (AGENTS.md rule 2).
- core/calcs.py: new daily_brent_wti_spread. For each day with both EIA spot
  prices it gives Brent minus WTI (USD/bbl, to the cent) and the change from
  the previous such day. Tests in tests/test_brent_wti_spread.py. The weekly
  runner adds these to `calculations` for every agent.
- steward/eia.py: the weekly balance request now also fetches Strategic
  Petroleum Reserve stocks (PET.WCSSTUS1.W, thousand barrels). core/calcs.py
  weekly_crude_balance adds spr_stock_change_kbbl, total_stock_change_kbbl
  (commercial plus SPR) and unexplained_incl_spr_kbbl when both weeks' SPR
  levels are there, and None otherwise. An SPR release adds barrels that are
  not production or imports, so it showed up as unexplained. EIA's crude
  "adjustment" is not published weekly through its API (monthly only), so it
  is not fetched.
- DOE SPR notices, typed in by the owner. DOE publishes no feed of SPR sales,
  exchanges or loans, so config/spr_notices.yaml holds them by hand (empty to
  start). steward/spr_notices.py checks each one (https link on energy.gov or
  spr.doe.gov, positive volume, delivery window in order, dated history with a
  timezone, no "rumored") and makes one evidence record (series
  DOE.SPR.SALE/EXCHANGE/LOAN, thousand barrels) and one event. `python -m run`
  saves new notices and new status entries, and stops with a message if a
  saved notice was edited. No network access, so no allowlist change.
- Schema: contracts/event.schema.json instrument gains "spr_release" (test in
  tests/test_spr_notices.py).
- Point-in-time for events: core/calcs.py events_as_of keeps only history
  entries at or before the run's cutoff and sets the status from the last one;
  run/weekly.py now passes the ledger through it (tests/test_events_as_of.py).
  Before, agents saw every event whatever its date.
- steward/spr_postings.py: fetches DOE SPR sale and exchange postings every run
  from www.spr.doe.gov (JSON lists behind the public notice pages, plus each
  posting's award and request-for-proposal PDFs). Code reads the barrels awarded
  and "as of" date, and the delivery months in RFP section B.1, by fixed
  patterns; a model never reads the PDFs. Each posting becomes evidence records
  and an spr_release event ("proposed", then "enacted" once awarded). First-seen
  time is the publication time. Problems are warnings and never stop the run.
- run/main.py saves fetched SPR events append-only: a new snapshot only when the
  status changes or a new record backs it.
- Allowlist: spr_doe (www.spr.doe.gov), owner-approved 2026-12-10, review in
  security/reviews/spr_doe.md. New dependency: pypdf.
- Weekly API crude change and consensus, typed in by the owner. Neither has a
  free feed, so `python -m run.enter_estimates` opens the two free calendar
  pages, suggests the week, asks for two numbers in million barrels and adds
  them to store/weekly_estimates.yaml (kept out of git) with the time typed,
  which is used as published_at. steward/weekly_estimates.py checks each entry
  (Friday week ending, known figure, a number no larger than 50 million
  barrels, entered_at with a timezone and not in the future, https link) and
  makes one evidence record in thousand barrels. `python -m run` saves new ones
  and stops with a message if a saved one was edited.
- core/calcs.py weekly_stock_surprise: API minus consensus, EIA minus consensus
  and EIA minus API, per week, in thousand barrels; given to the agents as
  stock_surprise_week_ending_<date> (tests/test_stock_surprise.py).
- scripts/install_reminder.ps1 sets a Windows scheduled task (Tuesday 5 pm,
  Wednesday 9 am) that starts scripts/weekly_estimates.cmd. No network access
  from Python, so no allowlist change.
- steward/futures.py: NYMEX WTI (CL) official daily settlements per contract
  month from Massive's free Futures Basic plan (personal, non-commercial use).
  Each run asks for every contract that may have been among the front six
  months in the last ten days (6 or 7 calls, paced to the plan's 5 a minute)
  and keeps only settlement_price,
  session_end_date and ticker. The session still trading has no settlement and
  is skipped. First fetch time is published_at. Problems and a missing
  MASSIVE_API_KEY are warnings and never stop the run.
- core/calcs.py daily_cl_curve: the CL curve M1 to M6 per day, with M1-M2 and
  M1-M6 spreads and their day-on-day changes. M1 is the earliest contract that
  settled that day, so an expiry needs no calendar; the curve stops at the first
  missing month, and changes are None across a roll. Given to the agents as
  cl_curve_<date> (tests/test_cl_curve.py).
- run/main.py: the default question names its resolution series: US commercial
  crude stocks, PET.WCESTUS1.W, which excludes the SPR.
- Allowlist: massive_futures (api.massive.com), owner-approved 2026-12-10,
  review in security/reviews/massive_futures.md.
- steward/eia.py fetch_monthly_crude_transfers: EIA's monthly "transfers to
  crude oil supply" (crude side, PET.M_EPC0_TVP_NUS_MBBLD.M, thousand b/d), the
  latest three months, fetched with the weekly balance. published_at is the
  first fetch time.
- core/calcs.py weekly_crude_balance: four new fields.
  - adjustment_plus_transfers_kbd: the residual including the SPR, per day. It
    equals the two lines that close EIA's weekly balance, transfers plus
    adjustment (checked against Table 1 for the weeks ending 2026-11-20 and
    2026-11-27).
  - transfers_baseline_month and transfers_baseline_kbd: the latest monthly
    transfers ending on or before the week.
  - adjustment_estimate_kbd: the per-day residual minus that baseline, a rough
    weekly adjustment.
- core/calcs.py spr_delivery_pace: for each SPR release (not proposed or
  revoked) with a delivery window and a DOE volume, the even-delivery pace,
  what should have left by the latest EIA SPR week, what did leave (SPR stocks
  at the last week before the window minus the latest), the shortfall, the
  barrels and days remaining, the pace needed to finish in the window and the
  days to finish at the observed pace. The draw is the whole reserve's change,
  so releases with overlapping windows are named. Given to the agents as
  spr_pace_<event_id> (tests/test_spr_pace.py); agents/03-mechanism-crude.md
  points to it.
- core/calcs.py spr_scheduled_week: the barrels the SPR releases are due to
  deliver in the next EIA week, at an even pace (scheduled_kbbl) and at the
  pace needed to finish on time (catch_up_kbbl, None when releases overlap).
  Given to the agents as spr_scheduled_week_ending_<date>.
- steward/eia.py: the weekly balance now fetches eight weeks (was four), so an
  SPR level from before a recent release's delivery window is in the store.
- agents/03-mechanism-crude.md: an SPR checklist (barrels per day, moved not
  produced, size against the disruption, where the barrels land, crude versus
  products, the emergency buffer). agents/05-challenger.md: SPR rival
  explanations. tests/test_agent_specs.py checks both.
- core/calcs.py spr_combined_pace: overlapping releases share one reserve draw,
  so they are compared with it together (expected, drawn, shortfall,
  remaining). spr_delivery_pace now leaves a release's own observed pace,
  shortfall, remaining, required pace and days to finish empty when it
  overlaps another. Given to the agents as spr_combined_pace_<date>.
- agents/03-mechanism-crude.md: an SPR shortfall is against an even pace, not a
  lifting schedule; delayed versus lost barrels; refinery runs and imports show
  whether demand or supply drives it. agents/05-challenger.md: backwardation
  alone weakly explains late pickups. From an Ask Ray answer, 2026-12-10.
- run/ask_ray.py: questions for the owner to put to the Ask Ray chatbot when a
  run is stuck on cause and effect. A question is raised only when the
  orchestrator classes a disagreement as mechanism or expectations, or a scored
  forecast missed for a mechanism, expectations or counterforce reason; at most
  two per run. `python -m run` prints them under "Ask Ray Answer" and saves them
  in store/ask_ray.yaml (git-ignored: the repository is public). Numbers in
  agent text are replaced with [number], so licensed prices never leave the
  project. `python -m run.ask_ray` lists open questions, adds one by hand, or
  saves a pasted answer. The agents never read the answers. docs/ASK_RAY.md.
- run/weekly.py: the final decision keeps the orchestrator's disagreement_class.
- contracts/event.schema.json: optional spr_terms on SPR events: release_type
  (sale, exchange, loan), authority (congressional_mandate, emergency, other,
  unknown) and, for an exchange or loan, earliest_return_month and
  latest_return_month (YYYY-MM). Tests in tests/test_spr_notices.py.
- steward/spr_postings.py return_months: the range of return periods in the
  RFP's section B.1 tables (the award does not say which period each contractor
  chose). Postings carry spr_terms; authority stays unknown because DOE's
  documents do not give it. run/main.py saves a new snapshot when a posting's
  terms change.
- steward/spr_notices.py: optional authority, return_start and return_end.
- core/calcs.py spr_delivery_pace: each row carries release_type, authority and
  the return months.
- agents/04-expectations.md: what a mandated sale, an emergency drawdown and an
  exchange usually price in, and what counts as a surprise.
  agents/03-mechanism-crude.md: moving barrels from the SPR to commercial tanks
  changes who holds them, not total US stocks; when exchange returns begin.
  Both from an Ask Ray answer, 2026-12-10.
- contracts/event.schema.json: spr_terms may carry grades (sweet, sour) and
  sites (Bayou Choctaw, Big Hill, Bryan Mound, West Hackberry); null when the
  RFP could not be read. Optional, so earlier terms stay valid. Tests in
  tests/test_spr_postings.py.
- steward/spr_postings.py grades_and_sites: the streams and sites offered, from
  the rows of the RFP's section B.1 tables. The award does not say which rows
  were awarded. A warning when they cannot be read.
  core/calcs.py spr_delivery_pace: each row carries grades and sites.
- steward/eia.py: the weekly balance request also brings Cushing crude stocks
  (W_EPC0_SAX_YCUOK_MBBL), Gulf Coast (PADD 3) crude stocks (WCESTP31),
  PADD 3 commercial crude imports (WCEIMP32) and PADD 3 refiner net input
  (WCRRIP32), with geography "Cushing, OK" or "PADD 3". Same EIA route, no new
  source. core/calcs.py weekly_regional_crude: their levels and week-on-week
  changes, given to the agents as regional_crude_week_ending_<date>.
- core/calcs.py daily_cl_curve: M2-M3 and its day-on-day change, to check
  whether an M1-M2 move is only the front month.
- agents/03-mechanism-crude.md: a sour Gulf Coast release reaches Cushing only
  by displacement; how PADD 3 imports, PADD 3 runs, Cushing stocks and M2-M3
  separate the routes; the missing Gulf sour, coast-Cushing and pipeline data go
  under missing_information. agents/05-challenger.md: the matching rivals.
  From an Ask Ray answer, 2026-12-10.
- agents/03-mechanism-crude.md: read the regional crude series over several
  weeks for where SPR barrels were offset (import replacement, refinery
  absorption, the Cushing link); higher runs do not by themselves weaken M1-M2;
  PADD 3 stocks alone do not tell the routes apart; conflicting signals are
  mixed or unresolved; no seasonal baseline exists yet. Corrects the first
  version, which read lower imports or higher runs as supporting the Cushing
  link. agents/05-challenger.md: look-alikes for a Cushing link. From the Ask
  Ray answer ray_58e724979e, 2026-12-10.
- core/calcs.py spr_shortfall_change with tests: the combined SPR shortfall's
  change over the latest EIA week (barrels scheduled in the week minus barrels
  drawn), labelled faster, slower or on_schedule. None when the week before is
  missing or covered different releases. spr_combined_pace takes an optional
  week to read the figure as it stood then. Listed in the weekly run as
  spr_shortfall_change_<date>.
- core/calcs.py weekly_regional_crude: four-week stock changes for Cushing and
  PADD 3 and four-week averages for PADD 3 imports and refinery input
  (REGIONAL_LOOKBACK_WEEKS = 4; Ask Ray: one week misleads; ray_b193674462 may
  change the number).
- agents/03-mechanism-crude.md: read the four-week figures, and read a narrowing
  shortfall as catch-up and one that keeps widening as a lasting delay.
- core/calcs.py spr_combined_pace: last_delivery_end, days_left_to_last_end and
  required_pace_kbd (remaining barrels over the days left to the last window's
  end). spr_shortfall_change: weeks_widening (weeks in a row the shortfall grew),
  drawn_pace_kbd (the week's draw per day) and required_pace_kbd. With tests.
- agents/03-mechanism-crude.md: three or four widening weeks are a flag, not
  proof; judge a lasting delay against the deadline and the pace needed to catch
  up; capacity limits are missing information; delayed barrels may relieve a
  later period; stocks alone cannot show missing SPR deliveries. From the Ask
  Ray answer ray_8be3c33595, 2026-12-10.
- core/calcs.py spr_allocation_scenarios with tests: splits the shared SPR draw
  between overlapping releases two ways (earliest deadline first; in proportion
  to the barrels each schedule had due) and gives each release's remaining
  barrels, required pace to its own deadline, and barrels still owed after its
  window closed. Listed in the weekly run as spr_allocation_scenarios_<date>.
- agents/03-mechanism-crude.md: a shared draw shows combined execution, not
  contract priority; the split is a scenario, not a fact; a closed window with
  barrels owed is a missed schedule, not cancellation, and stays unresolved
  without a DOE record. From the Ask Ray answer ray_49e9d5c3fa, 2026-12-10.
- core/calcs.py spr_delivery_months with tests: the barrels SPR releases still
  have scheduled, added up by delivery month, with each month's place on the CL
  curve (M1 to M6, expired, or past the curve). Listed in the weekly run as
  spr_delivery_months_<date>.
- agents/03-mechanism-crude.md: tie an M1-M2 argument to the months the barrels
  fall in; spreads can price an expected miss before any announcement; no single
  signal shows it is priced in; say "consistent with partial anticipation", not
  "fully priced in". From the Ask Ray answer ray_2918db9d9b, 2026-12-10.
- agents/03-mechanism-crude.md: a miss in an expired contract month does not
  roll into the next front month; it shows first in Gulf Coast sour
  differentials; a delay strengthens the period losing barrels against the one
  gaining them, so catch-up into today's M1 can weaken M1-M2; net easing is
  catch-up minus inherited stock draws. agents/05-challenger.md: the matching
  rivals. From the Ask Ray answer ray_4570345c50, 2026-12-10.
- E2a-1, regional history backfill. steward/eia.py fetch_regional_history with
  tests: every week in a date range of the four Cushing and Gulf Coast series,
  in one EIA request (at most 5000 rows). Records end in `_backfill` and carry
  vintage `latest_at_retrieval`, since they are today's EIA values, not first
  releases; published_at stays the Wednesday 10:30 Eastern after each Friday
  (weekly values are rarely revised). No schema change.
- run/backfill.py with tests: `python -m run.backfill --years 10` saves that
  history and skips any series-week the store already has. No model call.
- run/weekly.py: history records are no longer sent to the models (core/ and
  the citation check still use them), and only the latest eight
  regional_crude_week_ending_<date> entries are listed, so a paid run does not
  grow with the history.
- E2a-2, regional seasonal comparison. core/calcs.py regional_seasonal with
  tests: the latest Cushing and Gulf Coast week against every week of the
  prior 5 and 10 years whose Friday is within 17 days of the same date (five
  Fridays a year). For Cushing and PADD 3 stock changes (weekly and four-week)
  and PADD 3 imports and refinery input: n, years, mean, median, 10% trimmed
  mean, stdev, deviation from mean and median, and deviation in stdevs. No
  curve variables. Listed in the weekly run as
  regional_seasonal_week_ending_<date>, citing only the latest week's records.
  From the Ask Ray answer ray_b193674462, 2026-12-10.
- agents/03-mechanism-crude.md: use that comparison to judge what is usual,
  quote mean and median, trust it less when they or 5y and 10y disagree, and
  treat "seasonally unusual" as different from a fundamental surprise.
- E2b-1, out-of-sample test of the seasonal baseline (Ask Ray ray_b193674462:
  choose the method by rolling out-of-sample forecasting). core/calcs.py
  regional_seasonal_backtest with tests: every past regional week is a target,
  its expected value comes only from earlier years, and a target counts for a
  span only when all N earlier years have a week in the window. Per metric,
  span and estimator (mean, median, trimmed mean): weeks, bias, mean absolute
  error and RMSE, also on only the targets every span can test; code picks the
  lowest error there once at least 52 weeks were tested, otherwise none.
  regional_seasonal_surprise with tests: actual minus seasonal expected weekly
  stock change for Cushing and PADD 3, summed over the last 3 and 4 weeks, for
  every span and estimator plus the chosen one. regional_seasonal now shares
  the window lookup (by date, so it stays fast); its results are unchanged.
  Listed in the weekly run as regional_seasonal_backtest_<date> and
  regional_surprise_week_ending_<date>. No schema change.
- agents/03-mechanism-crude.md: prefer the chosen baseline, quote the surprise
  figures without adding up weeks, and treat it as a surprise against the
  season, not against analyst expectations.
- E2b-2a, regional disruption ledger (Ask Ray ray_080a131fb7). New schema
  contracts/regional_disruption.schema.json with tests: one owner-typed
  Gulf Coast or Cushing disruption (location, kind, cause, capacity lost %,
  its denominator, start, restoration or null, optional storm_landfall,
  https evidence links, status confirmed or uncertain).
  config/regional_disruptions.yaml (empty, with the rules in its header);
  steward/regional_disruptions.py checks each entry and gives a reason for any
  it rejects. core/disruptions.py with tests: an event counts at >= 5% of
  capacity (Gulf Coast) or >= 10% (Cushing) for >= 2 days; severe at >= 20% or
  >= 7 days; it excludes every Saturday-to-Friday EIA week it touches plus 2
  complete weeks after restoration (4 if severe), by the calendar. Only
  confirmed entries count unless asked. Routine maintenance and the year-end
  tax draw (ray_d18c792ec3) are seasonality and are not entered. Not yet used
  by the seasonal figures (E2b-2b).
- E2b-2c, drafted disruption entries. config/regional_disruptions.yaml now
  lists 20 events drafted by Claude from EIA, DOE, BSEE, PHMSA and news
  pages, all status uncertain, so none changes any figure until the owner
  checks its links and marks it confirmed: Gulf Coast refinery outages
  (Gustav and Ike 2008, Isaac 2012, Harvey 2017, Laura 2020, the February 2021
  freeze, Ida 2021), Gulf of Mexico offshore shut-ins (2008, Isaac, Nate,
  Barry, Marco/Laura, Delta, Ida, Francine, Helene) and Keystone outages into
  Cushing (2017, 2019, 2022, 2025). Each entry's notes say which figures are
  estimates. No code change.
- E2b-2b, disruptions leave the seasonal baseline (Ask Ray ray_080a131fb7).
  core/calcs.py regional_seasonal, regional_seasonal_backtest and
  regional_seasonal_surprise take an optional `excluded` ({location: {week:
  [ids]}}): Cushing figures drop Cushing weeks, PADD 3 figures drop Gulf Coast
  weeks, and a four-week figure drops out if any of its four weeks is
  excluded. The latest actual and the weeks summed are never dropped; they are
  named instead. The backtest also skips disrupted targets, so it measures
  accuracy in normal operations. Without `excluded` the results are unchanged.
  New regional_disruption_check puts both versions side by side and flags
  large gaps (at least half a seasonal stdev of the removed version).
  core/disruptions.py adds entries_as_of (no later knowledge: an event not yet
  started is left out, one restored later counts as ongoing) and
  regional_exclusions. The weekly run reads config/regional_disruptions.yaml
  (confirmed entries only), lists regional_disruption_check_<date>, and notes
  any rejected entry in open_issues without stopping. No schema change.
- agents/03-mechanism-crude.md: quote both versions and lean on the removed one
  when large_gaps lists a figure; a disruption in the latest week is real.
- E2b-2d, disruption sensitivity (Ask Ray ray_08889b2383). core/disruptions.py
  excluded_weeks and regional_exclusions take an optional recovery_weeks (one
  tail for every event, or one per kind; default unchanged: 2, or 4 if severe).
  New sensitivity_exclusions with tests builds fixed scenarios: confirmed,
  confirmed_and_uncertain, tail_1w/2w/4w, by_kind (upstream 2 weeks; refinery
  and port 4; Cushing keeps the severity rule) and landfall_storms.
  core/calcs.py regional_disruption_sensitivity with tests: per scenario the
  latest deviation_in_stdevs, the backtest pick and the chosen 3- and 4-week
  surprise; a scenario that removes the same weeks as an earlier one only
  names it (same_as); `sensitive` lists figures that move by at least half a
  seasonal stdev across scenarios. Listed in the weekly run as
  regional_disruption_sensitivity_<date>. No schema change.
- agents/03-mechanism-crude.md: when sensitive lists a figure, quote the range
  and never pick the scenario that suits the thesis; a normal weekly change
  does not mean the stock level is back on its seasonal path.
- E2c, year-end window (Ask Ray ray_d18c792ec3). core/calcs.py
  regional_year_end with tests: from late November to four weeks into January,
  PADD 3 and Cushing stock change since a fixed start (the Friday five weeks
  before the year-end week, which is the Friday from December 25 to 31), week
  by week, against the same weeks of each prior season over 5 and 10 years
  (median, min, max, seasons used, deviation from the median, and position:
  below, within or above the prior range). Also the whole
  draw to the year-end week and the four-week January rebuild once each is in.
  Seasons are lined up on their year-end week, so dates match within three
  days. An optional `excluded` drops a prior season from any figure whose weeks
  a disruption touched; this season's figures are kept and the disruption
  named. Outside the window it returns None. The weekly run lists it as
  regional_year_end_<date>, with confirmed ledger disruptions removed. No
  schema change.
- agents/03-mechanism-crude.md: the year-end draw is expected (partly tax
  driven); read the deviation from the median and the range, not the headline
  draw; an ownership change alone does not cut PADD 3 stocks.
- run/keys.py with tests: `python -m run.keys` lists each API key and its end
  date (NAME_EXPIRES in .env), never its value; `renew` replaces one in .env
  after a y, and tests a new Claude key before saving it. An optional daily
  Windows check (scripts/install_key_check.ps1) asks three weeks ahead.
  docs/KEYS.md explains it.
- core/llm.py: check_access (free) says whether the Claude key works.
  CLAUDE_AUTH=signin, off by default, uses an `ant auth login` browser sign-in
  instead of ANTHROPIC_API_KEY; the address stays pinned. Needs anthropic>=2.17.
- .env.example: MASSIVE_API_KEY slot.
