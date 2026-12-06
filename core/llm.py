"""The only file allowed to import the Anthropic SDK.

Every model call passes the same checkpoint as API calls: the evaluator
(PHYLAX-NOUS once connected, BasicEvaluator until then) may block the request,
the reply is screened before any agent reads it, and each call is written to the
audit log. Prompts and replies are not logged, only metadata.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

from core.gateway import ROOT, BasicEvaluator, GatewayBlocked, Request

SOURCE_ID = "anthropic_api"
HOST = "api.anthropic.com"


class _Messages:
    def __init__(self, outer):
        self._outer = outer

    def create(self, **kwargs):
        return self._outer._create(**kwargs)


class GuardedClient:
    def __init__(self, inner, audit_path=ROOT / "store" / "audit.jsonl", evaluator=None):
        self.inner = inner
        self.audit_path = Path(audit_path)
        self.evaluator = evaluator or BasicEvaluator()
        self.messages = _Messages(self)

    def _log(self, model, decision, reason="", nchars=None):
        self.audit_path.parent.mkdir(parents=True, exist_ok=True)
        rec = {"at": datetime.now(timezone.utc).isoformat(), "source_id": SOURCE_ID,
               "url": f"https://{HOST}/v1/messages", "model": model,
               "decision": decision, "reason": reason, "chars": nchars}
        with self.audit_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec) + "\n")

    def _create(self, **kwargs):
        model = kwargs.get("model", "")
        req = Request(SOURCE_ID, f"https://{HOST}/v1/messages", HOST)
        v = self.evaluator.check_request(req)
        if not v.allow:
            self._log(model, "blocked", v.reason)
            raise GatewayBlocked(f"{SOURCE_ID}: {v.reason}")
        response = self.inner.messages.create(**kwargs)
        text = "".join(getattr(b, "text", "") for b in getattr(response, "content", []) or [])
        v = self.evaluator.check_response(req, text.encode("utf-8"))
        if not v.allow:
            self._log(model, "quarantined", v.reason, len(text))
            raise GatewayBlocked(f"{SOURCE_ID}: {v.reason}")
        self._log(model, "allowed", nchars=len(text))
        return response


def default_client(audit_path=ROOT / "store" / "audit.jsonl", evaluator=None) -> GuardedClient:
    """Anthropic client behind the checkpoint. Key from ANTHROPIC_API_KEY, never logged."""
    key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if not key:
        raise RuntimeError("ANTHROPIC_API_KEY is missing")
    import anthropic

    return GuardedClient(anthropic.Anthropic(api_key=key), audit_path=audit_path, evaluator=evaluator)
