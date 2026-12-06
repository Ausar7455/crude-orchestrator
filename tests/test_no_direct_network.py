"""Every network call must go through core/gateway.py. This test fails the build
if any other Python file imports a networking or LLM client library directly."""
import ast
from pathlib import Path

ROOT = Path(__file__).parents[1]
FORBIDDEN = {"requests", "httpx", "aiohttp", "urllib.request", "urllib3", "http.client",
             "socket", "anthropic", "openai", "mcp", "websockets", "ftplib", "smtplib"}
ALLOWED_FILES = {"core/gateway.py", "core/llm.py"}  # the only doors to the outside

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
        if rel.startswith((".venv/", "tests/")) or rel in ALLOWED_FILES:
            continue
        for name in imports(p):
            if any(name == f or name.startswith(f + ".") for f in FORBIDDEN):
                offenders.append(f"{rel}: {name}")
    assert not offenders, "Direct network imports found; use core.gateway instead:\n" + "\n".join(offenders)
