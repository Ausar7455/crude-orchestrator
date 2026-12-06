# The security gateway (one door to the internet)

Analogy: airport security. Every API call is a passenger. There is one checkpoint
(core/gateway.py), one passenger list (config/network_allowlist.yaml), one
security officer (the evaluator; PHYLAX-NOUS when connected) and one logbook
(store/audit.jsonl). Bags are screened on the way in, too: responses that contain
instruction-like text are quarantined, not passed to agents.

## What is enforced, and how
| Rule | Enforced by |
|---|---|
| Only allowlisted sources, exact hostname, HTTPS only | core/gateway.py + tests/test_gateway.py |
| Evaluator can block a request before it is sent | core/gateway.py (Evaluator plug-in) |
| Evaluator can quarantine a response | core/gateway.py |
| Every call logged, secrets redacted | core/gateway.py audit log |
| No other file can reach the network or an LLM directly | tests/test_no_direct_network.py (fails CI) |
| MCP servers listed with a review status | config/network_allowlist.yaml + tests/test_allowlist.py |

## Reviewing a new source or MCP server
1. Ask Cursor: "Use security/skills/auditing-mcp-servers-for-tool-poisoning to review
   the <name> MCP server, then fill in security/reviews/<name>.md from TEMPLATE.md."
2. Read the review. If you agree, set status: approved in config/network_allowlist.yaml.
   The tests refuse an approved server without a review file.

## Plugging in PHYLAX-NOUS
PHYLAX-NOUS becomes the evaluator: any object with
`check_request(req) -> Verdict` and `check_response(req, body) -> Verdict`.
Until it is connected, BasicEvaluator runs (allowlist, HTTPS, size limit,
prompt-injection text screen).

## Limits (be honest about these)
- This controls what the orchestrator's code does. It does not control Cursor
  itself: MCP servers you add inside Cursor's settings talk to Cursor directly.
  Review those by hand (or with PHYLAX-NOUS) before adding them, and keep the
  list in config/network_allowlist.yaml.
- A determined developer could bypass the test (for example with dynamic
  imports). The test stops accidents and AI coding assistants, not attackers.
  Running the orchestrator on a server with an outbound firewall that only
  allows the listed hosts closes that gap (medium budget tier).

## Prompts for Cursor
1. "Following AGENTS.md rule 8, build steward/eia.py using core.gateway.Gateway
   with config/network_allowlist.yaml. Write the tests first with a fake transport."
2. "Write core/llm.py: the only file allowed to import anthropic. Before each call,
   run the gateway evaluator on the prompt; log each call to store/audit.jsonl."
3. "Write core/phylax_adapter.py that implements the Evaluator protocol by calling
   PHYLAX-NOUS." (Needs PHYLAX-NOUS's interface first.)
