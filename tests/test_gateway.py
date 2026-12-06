import json
import pytest
from core.gateway import Gateway, Verdict, GatewayBlocked, redact

ALLOW = {"eia_api": "api.eia.gov", "cftc_cot": "publicreporting.cftc.gov"}

class FakeTransport:
    def __init__(self, body=b'{"ok": 1}', status=200):
        self.body, self.status, self.calls = body, status, []
    def __call__(self, url, timeout):
        self.calls.append((url, timeout))
        return self.status, self.body

class DenyAll:
    def check_request(self, req): return Verdict(False, "evaluator says no")
    def check_response(self, req, body): return Verdict(True, "")

class FlagBody:
    def check_request(self, req): return Verdict(True, "")
    def check_response(self, req, body): return Verdict(False, "injection pattern")

def gw(tmp_path, evaluator=None, transport=None):
    return Gateway(ALLOW, audit_path=tmp_path / "audit.jsonl", evaluator=evaluator,
                   transport=transport or FakeTransport(), timeout=10)

def audit(tmp_path):
    return [json.loads(l) for l in (tmp_path / "audit.jsonl").read_text().splitlines()]

def test_allowed_call_returns_body_and_is_audited(tmp_path):
    g = gw(tmp_path)
    assert g.fetch("eia_api", "https://api.eia.gov/v2/x?api_key=SECRET") == b'{"ok": 1}'
    rec = audit(tmp_path)[-1]
    assert rec["decision"] == "allowed" and rec["source_id"] == "eia_api"
    assert "SECRET" not in json.dumps(rec)

def test_unknown_source_blocked(tmp_path):
    with pytest.raises(GatewayBlocked):
        gw(tmp_path).fetch("random_site", "https://api.eia.gov/v2/x")
    assert audit(tmp_path)[-1]["decision"] == "blocked"

def test_host_must_match_source(tmp_path):
    with pytest.raises(GatewayBlocked):
        gw(tmp_path).fetch("eia_api", "https://evil.example.com/v2/x")

def test_https_only(tmp_path):
    with pytest.raises(GatewayBlocked):
        gw(tmp_path).fetch("eia_api", "http://api.eia.gov/v2/x")

def test_evaluator_can_block_request_before_network(tmp_path):
    t = FakeTransport()
    with pytest.raises(GatewayBlocked, match="evaluator says no"):
        gw(tmp_path, DenyAll(), t).fetch("eia_api", "https://api.eia.gov/v2/x")
    assert t.calls == []

def test_evaluator_can_quarantine_response(tmp_path):
    with pytest.raises(GatewayBlocked, match="injection pattern"):
        gw(tmp_path, FlagBody()).fetch("eia_api", "https://api.eia.gov/v2/x")
    assert audit(tmp_path)[-1]["decision"] == "quarantined"

def test_oversized_response_blocked(tmp_path):
    g = Gateway(ALLOW, audit_path=tmp_path / "a.jsonl", transport=FakeTransport(b"x" * 11), max_bytes=10)
    with pytest.raises(GatewayBlocked):
        g.fetch("eia_api", "https://api.eia.gov/v2/x")

def test_redact():
    assert redact("https://h/p?api_key=abc&x=1&token=t") == "https://h/p?api_key=REDACTED&x=1&token=REDACTED"

def test_default_gateway_reads_allowlist(tmp_path):
    from core.gateway import default_gateway
    g = default_gateway(audit_path=tmp_path / "a.jsonl")
    assert g.allowlist["eia_api"] == "api.eia.gov" and "cftc_cot" in g.allowlist

def test_fetch_json_decodes(tmp_path):
    g = gw(tmp_path)
    assert g.fetch_json("eia_api", "https://api.eia.gov/v2/x") == {"ok": 1}
