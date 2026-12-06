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

## 0.4.0 - 2026-12-06
- core/gateway.py: single network door (allowlist, HTTPS, evaluator plug-in for
  PHYLAX-NOUS, response quarantine, redacted audit log). Tests.
- security/skills: 5 vendored skills from Anthropic-Cybersecurity-Skills (Apache-2.0);
  security/reviews template; .cursor/rules/security.mdc; review-file test.
- tests/test_no_direct_network.py: build fails if any other file imports a
  network or LLM client. config/network_allowlist.yaml, docs/SECURITY_GATEWAY.md.
