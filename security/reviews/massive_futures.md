# Security review: massive_futures

- Reviewed on: 2026-12-10
- Reviewed by: Claude (owner approved adding api.massive.com in chat, same day); PHYLAX-NOUS not yet connected
- Kind: http_source
- Host: api.massive.com (Massive, formerly Polygon.io). HTTPS only, exact host match in core/gateway.py, and redirects are refused.
- Used by: steward/futures.py
- Plan and licence: Futures Basic, $0. The owner signed up and accepted the terms themselves. Massive's Market Data Terms grant use "solely for your own personal, non-business and non-commercial use", and accepting them includes CME's subscriber addendum (non-professional status). This means:
  - **No sharing or redistribution.** Settlements stay in store/research.db, which git ignores. They must not be published, committed or served to other users.
  - **No AI or ML training** on the data (terms section 5(g)). Agents reading numbers in a prompt is not training.
  - **No publishing an index, benchmark or settlement price** from the data (terms section 5(d)).
  - **Delete the data within 30 days if the licence ends** (terms section 8).
- What is fetched: `GET /futures/v1/aggs/{ticker}?resolution=1session&window_start.gte=<today-10d>&limit=50&apiKey=...`
  - Six or seven contracts per run: every contract that may have been among the front six months during the ten-day window, for example CLF7 to CLM7 on 10 December 2026.
  - The free plan allows 5 calls a minute. The fetcher paces itself: before a sixth call within a minute it waits until the minute is over, so a run never exceeds the limit (amended 2026-12-10, when the curve grew from 4 to 6 months).
  - Only `settlement_price`, `session_end_date` and `ticker` are kept from each bar.
- Skills applied: implementing-api-key-security-controls, detecting-indirect-prompt-injection, implementing-api-schema-validation-security
- Findings:
  - **Key storage:** the key is read only from `.env` as `MASSIVE_API_KEY`. `.env` is git-ignored (confirmed with `git check-ignore`). The key is never written to a record. A test checks that the key does not appear in any record built.
  - **Key in the URL (known risk):** Massive takes the key as the `apiKey` query parameter, and the gateway has no header support yet. This is how that is contained:
    - **Audit log:** `core.gateway.redact` rewrites `apiKey=` to `REDACTED`. After the live probes on 2026-12-10, the audit log contained the key 0 times.
    - **Error messages:** the gateway redacts its own error text, and steward/futures.py strips the key again before printing.
    - **Redirects:** refused, so the key is never sent on to another host.
    - **Browser:** none is involved, so the key cannot leak through browser history or a Referer header.
    - **What remains:** Massive's own server logs record the key, as they would for any request.
    - **Re-review trigger:** if the gateway gains header support, move the key to an `Authorization` header and review again.
  - **Prompt injection:** the response is JSON from a market-data API, and no free text from it is kept:
    - the ticker must equal the one requested
    - the date must match `YYYY-MM-DD`
    - the price must be a finite number

    The gateway's instruction-like-text check also runs on the raw body.
  - **Schema validation:** every record must pass contracts/evidence_record.schema.json, including the `contract` block (exchange, root, contract month), or it is rejected with a reason.
  - **Availability:** a missing key, an HTTP error or a rate limit (429) is printed as a warning. It never stops the weekly EIA run.
  - **Point-in-time:** the first fetch time is `published_at`. Massive's free plan is delayed about 8 hours ("8-hour historical"), and the session still trading has no `settlement_price`, so it is skipped.
- Residual risk: the key in the query string, as described above. Rotate the key in Massive's dashboard if it is ever exposed.
- Decision: approved
- Re-review by: 2027-06-10, or if Massive changes its free plan or terms, or the response shape changes
