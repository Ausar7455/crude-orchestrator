"""The single door between this project and the internet.

Analogy: airport security. Every API call walks through this one checkpoint:
it must be on the passenger list (allowlist), use a secure lane (HTTPS), pass
the security evaluator (PHYLAX-NOUS or the built-in basic checks), and leave a
record in the audit log. Responses are screened on the way back in, too.

No other file may import a network or LLM library; tests/test_no_direct_network.py
enforces that.
"""
from __future__ import annotations

import json
import re
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional, Protocol
from urllib.parse import urlparse

SECRET_PARAMS = re.compile(r"(?i)(api_key|apikey|token|key|secret|password|app_token)=([^&]+)")


def redact(url: str) -> str:
    return SECRET_PARAMS.sub(lambda m: f"{m.group(1)}=REDACTED", url)


@dataclass(frozen=True)
class Verdict:
    allow: bool
    reason: str = ""


@dataclass(frozen=True)
class Request:
    source_id: str
    url: str
    host: str


class Evaluator(Protocol):
    """Plug-in point for PHYLAX-NOUS. Any object with these two methods works."""
    def check_request(self, req: Request) -> Verdict: ...
    def check_response(self, req: Request, body: bytes) -> Verdict: ...


class BasicEvaluator:
    """Default checks until PHYLAX-NOUS is connected: flag obvious prompt-injection text."""
    # Narrow on purpose: phrases that only make sense as an attempt to give orders.
    # Ordinary analysis ("you are now looking at...") must pass.
    PATTERNS = re.compile(
        rb"(?i)(ignore (all |any )?(the )?(previous|prior|above) instructions"
        rb"|disregard (all |any )?(the )?(previous|prior|above) instructions"
        rb"|<\s*/?\s*system\s*>)"
    )

    def check_request(self, req: Request) -> Verdict:
        return Verdict(True)

    def check_response(self, req: Request, body: bytes) -> Verdict:
        if self.PATTERNS.search(body[:2_000_000]):
            return Verdict(False, "response contains instruction-like text")
        return Verdict(True)


class GatewayBlocked(Exception):
    pass


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse redirects: the allowlist and HTTPS check apply to the URL we asked for,
    so a redirect could land anywhere."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise GatewayBlocked(f"redirect to {redact(newurl)} refused")


_OPENER = urllib.request.build_opener(_NoRedirect)


def _read_capped(response, max_bytes: int) -> bytes:
    """Read at most max_bytes + 1 so an oversized body is spotted without buffering it all.

    If the server promised more bytes (Content-Length) than arrived and we are under
    the cap, the connection closed early: refuse the partial body.
    """
    body = response.read(max_bytes + 1)
    remaining = getattr(response, "length", None)
    if len(body) <= max_bytes and remaining:
        raise GatewayBlocked(f"truncated response ({remaining} bytes missing)")
    return body


def _urllib_transport(url: str, timeout: float, max_bytes: int):
    with _OPENER.open(url, timeout=timeout) as r:  # https and host checked by Gateway.fetch
        return r.status, _read_capped(r, max_bytes)


class Gateway:
    def __init__(self, allowlist: dict[str, str], audit_path: Path | str = "store/audit.jsonl",
                 evaluator: Optional[Evaluator] = None,
                 transport: Callable[[str, float, int], tuple[int, bytes]] = _urllib_transport,
                 timeout: float = 30, max_bytes: int = 20_000_000):
        self.allowlist = allowlist          # source_id -> exact hostname
        self.audit_path = Path(audit_path)
        self.evaluator = evaluator or BasicEvaluator()
        self.transport = transport
        self.timeout = timeout
        self.max_bytes = max_bytes

    def _log(self, req_or_url, source_id, decision, reason="", status=None, nbytes=None):
        self.audit_path.parent.mkdir(parents=True, exist_ok=True)
        rec = {"at": datetime.now(timezone.utc).isoformat(), "source_id": source_id,
               "url": redact(req_or_url), "decision": decision, "reason": reason,
               "status": status, "bytes": nbytes}
        with self.audit_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec) + "\n")

    def _block(self, url, source_id, reason, decision="blocked"):
        self._log(url, source_id, decision, reason)
        raise GatewayBlocked(f"{source_id}: {reason}")

    def fetch(self, source_id: str, url: str) -> bytes:
        parsed = urlparse(url)
        if source_id not in self.allowlist:
            self._block(url, source_id, "source not on allowlist")
        if parsed.scheme != "https":
            self._block(url, source_id, "https required")
        if parsed.hostname != self.allowlist[source_id]:
            self._block(url, source_id, f"host {parsed.hostname} does not match allowlist")
        req = Request(source_id, url, parsed.hostname)
        v = self.evaluator.check_request(req)
        if not v.allow:
            self._block(url, source_id, v.reason)
        failure = None
        try:
            status, body = self.transport(url, self.timeout, self.max_bytes)
        except GatewayBlocked as exc:
            failure = (redact(str(exc)), "blocked")
        except Exception as exc:  # network errors can echo the URL, so redact before logging
            failure = (redact(f"{type(exc).__name__}: {exc}"), "failed")
        if failure:
            # Raised outside the except block so the raw error (and any secret in its
            # URL) is not chained onto the traceback.
            self._block(url, source_id, failure[0], failure[1])
        if len(body) > self.max_bytes:
            self._block(url, source_id, "response too large", "quarantined")
        v = self.evaluator.check_response(req, body)
        if not v.allow:
            self._block(url, source_id, v.reason, "quarantined")
        self._log(url, source_id, "allowed", status=status, nbytes=len(body))
        return body

    def fetch_json(self, source_id: str, url: str):
        return json.loads(self.fetch(source_id, url).decode("utf-8"))



ROOT = Path(__file__).resolve().parents[1]


def load_allowlist(path: Path | str = ROOT / "config" / "network_allowlist.yaml") -> dict[str, str]:
    import yaml
    return dict(yaml.safe_load(Path(path).read_text())["http_sources"])


def default_gateway(audit_path: Path | str | None = None, evaluator=None) -> Gateway:
    """The gateway every fetcher uses unless a test passes its own reader."""
    audit_path = audit_path or ROOT / "store" / "audit.jsonl"
    return Gateway(load_allowlist(), audit_path=audit_path, evaluator=evaluator)
