"""Every network call must go through core/gateway.py. This test fails the build
if any other Python file imports a networking or LLM client library directly."""
import ast
from pathlib import Path

ROOT = Path(__file__).parents[1]
FORBIDDEN = {"requests", "httpx", "aiohttp", "urllib.request", "urllib3", "http.client",
             "socket", "anthropic", "openai", "mcp", "websockets", "ftplib", "smtplib"}
ALLOWED_FILES = {"core/gateway.py", "core/llm.py"}  # the only doors to the outside
# Security audit tools run by a person to inspect a server before approval. They
# must connect to the server they audit, and never run inside the orchestrator.
# Each entry is one exact file; adding one is a rule change the owner approves.
AUDIT_TOOLS = {"security/skills/auditing-mcp-servers-for-tool-poisoning/scripts/agent.py"}

def imports(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from (a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            yield node.module
            yield from (f"{node.module}.{a.name}" for a in node.names)

def test_only_gateway_touches_the_network():
    offenders = []
    for p in ROOT.rglob("*.py"):
        rel = p.relative_to(ROOT).as_posix()
        if rel.startswith((".venv/", "tests/")) or rel in ALLOWED_FILES | AUDIT_TOOLS:
            continue
        for name in imports(p):
            if any(name == f or name.startswith(f + ".") for f in FORBIDDEN):
                offenders.append(f"{rel}: {name}")
    assert not offenders, "Direct network imports found; use core.gateway instead:\n" + "\n".join(offenders)


def test_orchestrator_code_never_imports_security_audit_tools():
    for p in ROOT.rglob("*.py"):
        rel = p.relative_to(ROOT).as_posix()
        if rel.startswith((".venv/", "tests/", "security/")):
            continue
        for name in imports(p):
            assert not name.startswith("security"), f"{rel} imports audit tool {name}"
