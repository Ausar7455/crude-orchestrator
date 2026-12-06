# Security review: fred_api

- Reviewed on: 2026-12-06
- Reviewed by: Claude (owner approval requested in chat, same day); PHYLAX-NOUS not yet connected
- Kind: http_source
- Host: api.stlouisfed.org (HTTPS only, exact host match in core/gateway.py)
- Skills applied: implementing-api-key-security-controls, detecting-indirect-prompt-injection
- Findings:
  - Official Federal Reserve Bank of St. Louis API; read-only economic data.
  - The key travels as an `api_key` query parameter. The gateway redacts it in the
    audit log and in error messages; it must never be printed or committed.
  - Responses are numeric JSON series; the gateway's response screen still applies.
- Decision: approved
- Re-review by: 2027-06-06, or if FRED changes its authentication method
