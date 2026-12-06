# Security review: gdelt_doc

- Reviewed on: 2026-12-06
- Reviewed by: Claude (owner approved adding GDELT in chat, same day); PHYLAX-NOUS not yet connected
- Kind: http_source
- Host: api.gdeltproject.org (official GDELT DOC 2.0 API; HTTPS only, exact host match)
- Not covered: GDELT Cloud (paid reseller) and its MCP server; not approved.
- Skills applied: detecting-indirect-prompt-injection, implementing-api-schema-validation-security
- Findings:
  - No key or account; nothing secret is sent.
  - Rate-limited (HTTP 429). The steward makes one call every 6 seconds with backoff.
  - Only timeline numbers are stored (mode=timelinevol). Article titles and URLs are
    not requested, so no third-party article text reaches an agent.
  - Values are GDELT estimates and can be adjusted later; records carry the query.
- Decision: approved
- Re-review by: 2027-06-06, or before requesting article lists (mode=artlist)
