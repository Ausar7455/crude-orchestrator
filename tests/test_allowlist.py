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

ROOT = Path(__file__).parents[1]

def test_approved_mcp_servers_have_a_review_file():
    for name, s in CFG["mcp_servers"].items():
        if s["status"] == "approved":
            assert (ROOT / "security" / "reviews" / f"{name}.md").exists(), f"missing review for {name}"

def test_security_skills_are_present():
    skills = ROOT / "security" / "skills"
    for s in ["auditing-mcp-servers-for-tool-poisoning", "detecting-indirect-prompt-injection",
              "implementing-api-key-security-controls", "implementing-llm-guardrails-for-security",
              "implementing-api-schema-validation-security"]:
        assert (skills / s / "SKILL.md").exists(), s

def test_fred_api_is_allowlisted_with_a_review():
    assert CFG["http_sources"]["fred_api"] == "api.stlouisfed.org"
    assert (ROOT / "security" / "reviews" / "fred_api.md").exists()

def test_gdelt_doc_api_is_allowlisted_with_a_review():
    assert CFG["http_sources"]["gdelt_doc"] == "api.gdeltproject.org"
    assert (ROOT / "security" / "reviews" / "gdelt_doc.md").exists()


def test_spr_doe_is_allowlisted_with_a_review():
    assert CFG["http_sources"]["spr_doe"] == "www.spr.doe.gov"
    assert (ROOT / "security" / "reviews" / "spr_doe.md").exists()


def test_massive_is_allowlisted_with_a_review():
    assert CFG["http_sources"]["massive_futures"] == "api.massive.com"
    assert (ROOT / "security" / "reviews" / "massive_futures.md").exists()
