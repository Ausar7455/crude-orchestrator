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

    def _log(self, model, decision, reason="", nchars=None, stop_reason=None):
        self.audit_path.parent.mkdir(parents=True, exist_ok=True)
        rec = {"at": datetime.now(timezone.utc).isoformat(), "source_id": SOURCE_ID,
               "url": f"https://{HOST}/v1/messages", "model": model,
               "decision": decision, "reason": reason, "chars": nchars,
               "stop_reason": stop_reason}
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
        # Why the model stopped writing: "end_turn" means it finished;
        # "max_tokens" means it ran out of room and the reply is cut off.
        stop = getattr(response, "stop_reason", None)
        v = self.evaluator.check_response(req, text.encode("utf-8"))
        if not v.allow:
            self._log(model, "quarantined", v.reason, len(text), stop)
            raise GatewayBlocked(f"{SOURCE_ID}: {v.reason}")
        self._log(model, "allowed", nchars=len(text), stop_reason=stop)
        return response


def uses_sign_in(environ=None) -> bool:
    """True when .env says CLAUDE_AUTH=signin: a browser sign-in replaces the API key."""
    values = os.environ if environ is None else environ
    return values.get("CLAUDE_AUTH", "").strip().lower() == "signin"


def _pinned_url() -> str:
    """The one address Claude calls may go to. Refuses an override to any other host."""
    from urllib.parse import urlparse

    from core.gateway import load_allowlist

    host = load_allowlist()[SOURCE_ID]
    override = os.environ.get("ANTHROPIC_BASE_URL", "").strip()
    if override and urlparse(override).hostname != host:
        raise GatewayBlocked(f"{SOURCE_ID}: ANTHROPIC_BASE_URL points to a host not on the allowlist")
    return f"https://{host}"


def _sdk_client():
    """The Anthropic SDK client, on the API key or on the browser sign-in.

    The sign-in is used only when CLAUDE_AUTH=signin, so a missing key never
    switches to someone's sign-in (and its bill) without being asked.
    """
    if uses_sign_in():
        base_url = _pinned_url()
        # A key in the environment, even a blank one, would win over the sign-in.
        for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
            os.environ.pop(name, None)
        import anthropic

        client = anthropic.Anthropic(base_url=base_url)
        if client.credentials is None:
            raise RuntimeError("Not signed in to Claude. Run: ant auth login")
        return client
    key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if not key:
        raise RuntimeError("ANTHROPIC_API_KEY is missing")
    base_url = _pinned_url()
    import anthropic

    # Pin the base URL so the SDK cannot send the key anywhere else.
    return anthropic.Anthropic(api_key=key, base_url=base_url)


def default_client(audit_path=ROOT / "store" / "audit.jsonl", evaluator=None) -> GuardedClient:
    """Anthropic client behind the checkpoint. The key or sign-in is never logged."""
    return GuardedClient(_sdk_client(), audit_path=audit_path, evaluator=evaluator)


def check_access(api_key: str | None = None, audit_path=ROOT / "store" / "audit.jsonl",
                 make_client=None) -> str:
    """Ask Claude whether the key or sign-in still works. Free: it lists one model.

    Returns "ok", "refused" (renew it), "missing", "offline", or "unclear" (for
    example Claude is busy; it says nothing about the key). `api_key` tests a new
    key before it is saved. Error text is never returned: it could hold a secret.
    """
    import anthropic
    from anthropic.lib.credentials import WorkloadIdentityError

    try:
        if make_client is not None:
            client = make_client()
        elif api_key:
            client = anthropic.Anthropic(api_key=api_key, base_url=_pinned_url())
        else:
            client = _sdk_client()
    except RuntimeError:
        return "missing"
    except anthropic.AnthropicError:
        return "refused"  # the saved sign-in cannot be read
    try:
        client.models.list(limit=1)
        answer = "ok"
    except anthropic.APIConnectionError:
        answer = "offline"
    except (anthropic.AuthenticationError, anthropic.PermissionDeniedError):
        answer = "refused"
    except anthropic.APIStatusError:
        answer = "unclear"
    except WorkloadIdentityError as exc:  # renewing the sign-in failed
        answer = "unclear" if (exc.status_code or 0) >= 500 or exc.status_code == 429 else "refused"
    except anthropic.AnthropicError:
        answer = "refused"  # signed out, or the sign-in file is damaged
    path = Path(audit_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"at": datetime.now(timezone.utc).isoformat(), "source_id": SOURCE_ID,
                            "url": f"https://{HOST}/v1/models", "decision": "access check",
                            "reason": answer}) + "\n")
    return answer
