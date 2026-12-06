from pathlib import Path
import re
import yaml

CFG = yaml.safe_load((Path(__file__).parents[1] / "config" / "network_allowlist.yaml").read_text())

def test_http_sources_are_bare_hostnames():
    for sid, host in CFG["http_sources"].items():
        assert re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", host), f"{sid}: {host}"

def test_mcp_servers_are_https_and_have_review_status():
    for name, s in CFG["mcp_servers"].items():
        assert s["url"].startswith("https://"), name
        assert s["status"] in {"pending", "approved", "revoked"}, name
        if s["status"] == "approved":
            assert s["reviewed_by"] not in (None, "pending") and s["reviewed_on"], name
