# Vendored security skills

Copied unchanged from Anthropic-Cybersecurity-Skills (commit 54a79883), Apache-2.0
(see LICENSE-Apache-2.0 and each skill's LICENSE). Original authors are credited in
each SKILL.md. To update, re-copy from the source repo and note the new commit here.

| Skill | Used for in this project |
|---|---|
| auditing-mcp-servers-for-tool-poisoning | Review any MCP server before it is approved in config/network_allowlist.yaml |
| detecting-indirect-prompt-injection | Patterns for the gateway's response screen (BasicEvaluator) |
| implementing-api-key-security-controls | How keys are stored, rotated and kept out of logs |
| implementing-llm-guardrails-for-security | Input and output checks for core/llm.py |
| implementing-api-schema-validation-security | Validating API responses before they become evidence records |

Only audit servers you own or are allowed to test.
