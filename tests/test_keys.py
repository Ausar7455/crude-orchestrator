import types
from datetime import date

import anthropic
import httpx2
import pytest
from anthropic.lib.credentials import WorkloadIdentityError

from core import llm
from core.llm import check_access
from run import keys

TODAY = date(2026, 12, 30)


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in [*keys.PAGES, "CLAUDE_AUTH", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL", "ANTHROPIC_PROFILE"]:
        monkeypatch.setenv(name, "")  # so monkeypatch restores whatever a test loads
        monkeypatch.delenv(name)


def env(tmp_path, text):
    path = tmp_path / ".env"
    path.write_text(text, encoding="utf-8")
    return path


def failing(error):
    def call(**kw):
        raise error
    return lambda: types.SimpleNamespace(models=types.SimpleNamespace(list=call))


def status(code):
    response = httpx2.Response(code, request=httpx2.Request("GET", "https://api.anthropic.com/v1/models"))
    kind = {401: anthropic.AuthenticationError, 403: anthropic.PermissionDeniedError}.get(
        code, anthropic.InternalServerError)
    return kind("sk-secret", response=response, body=None)


# --- what is due ---

def test_key_is_due_from_three_weeks_before_its_end_date():
    values = {"ANTHROPIC_API_KEY": "k", "ANTHROPIC_API_KEY_EXPIRES": "2027-01-05"}
    assert keys.problems(values, date(2026, 12, 14), "ok") == {}
    assert "2027-01-05" in keys.problems(values, date(2026, 12, 15), "ok")["ANTHROPIC_API_KEY"]
    assert "expired" in keys.problems(values, date(2027, 1, 6), "ok")["ANTHROPIC_API_KEY"]


def test_refused_claude_access_is_due_but_being_offline_is_not():
    values = {"ANTHROPIC_API_KEY": "k"}
    assert "ANTHROPIC_API_KEY" in keys.problems(values, TODAY, "refused")
    assert keys.problems(values, TODAY, "offline") == {}
    assert keys.problems(values, TODAY, "unclear") == {}


def test_a_mistyped_date_is_reported_not_ignored():
    due = keys.problems({"EIA_API_KEY": "k", "EIA_API_KEY_EXPIRES": "Jan 5"}, TODAY, "ok")
    assert "not a date" in due["EIA_API_KEY"]


def test_sign_in_ignores_the_old_key_end_date():
    values = {"CLAUDE_AUTH": "signin", "ANTHROPIC_API_KEY": "k", "ANTHROPIC_API_KEY_EXPIRES": "2026-01-01"}
    assert keys.problems(values, TODAY, "ok") == {}


# --- .env edits ---

def test_set_values_keeps_other_lines_and_drops_repeats(tmp_path):
    path = env(tmp_path, "# note\nEIA_API_KEY=old\nFRED_API_KEY=f\nEIA_API_KEY=older\n")
    keys.set_values(path, {"EIA_API_KEY": "new", "EIA_API_KEY_EXPIRES": "2027-04-05"})
    assert path.read_text() == "# note\nEIA_API_KEY=new\nFRED_API_KEY=f\nEIA_API_KEY_EXPIRES=2027-04-05\n"
    assert [p.name for p in tmp_path.iterdir()] == [".env"]


def test_new_claude_key_is_saved_only_after_claude_accepts_it(tmp_path, capsys):
    path = env(tmp_path, "ANTHROPIC_API_KEY=old\n")
    asked = {"ask": lambda _: "2027-04-05", "secret": lambda _: "sk-new", "browse": lambda _: True}
    assert not keys.renew_key("ANTHROPIC_API_KEY", path, TODAY, check=lambda api_key: "refused", **asked)
    assert path.read_text() == "ANTHROPIC_API_KEY=old\n"
    assert keys.renew_key("ANTHROPIC_API_KEY", path, TODAY, check=lambda api_key: "ok", **asked)
    assert keys.read_env(path) == {"ANTHROPIC_API_KEY": "sk-new", "ANTHROPIC_API_KEY_EXPIRES": "2027-04-05"}
    assert "sk-new" not in capsys.readouterr().out


def test_a_key_with_no_end_date_clears_the_old_one(tmp_path):
    path = env(tmp_path, "EIA_API_KEY=old\nEIA_API_KEY_EXPIRES=2026-12-31\n")
    keys.renew_key("EIA_API_KEY", path, TODAY, ask=lambda _: "", secret=lambda _: "new", browse=lambda _: True)
    assert keys.problems(keys.read_env(path), TODAY, "ok") == {}


# --- the command ---

def test_watch_is_silent_and_uses_the_exit_code(tmp_path, capsys):
    path = env(tmp_path, "ANTHROPIC_API_KEY=k\nANTHROPIC_API_KEY_EXPIRES=2027-01-05\n")
    assert keys.main(["--watch"], env_path=path, today=TODAY, check=lambda: "ok") == keys.DUE
    assert keys.main(["--watch"], env_path=path, today=date(2026, 12, 1), check=lambda: "ok") == 0
    assert capsys.readouterr().out == ""


def test_list_never_prints_a_value(tmp_path, capsys):
    path = env(tmp_path, "ANTHROPIC_API_KEY=sk-secret\nEIA_API_KEY=eia-secret\n")
    assert keys.main([], env_path=path, today=TODAY, check=lambda: "ok") == 0
    assert "secret" not in capsys.readouterr().out


def test_nothing_is_renewed_without_a_yes(tmp_path):
    path = env(tmp_path, "CLAUDE_AUTH=signin\n")
    calls = []
    run = lambda answer: keys.main(["renew"], env_path=path, today=TODAY, check=lambda: "refused",
                                   ask=lambda _: answer, sign_in=lambda: calls.append(1) or True)
    assert run("") == keys.DUE and calls == []
    assert run("y") == 0 and calls == [1]


def test_sign_in_hides_any_key_from_the_tool(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "old")
    seen = {}
    ok = keys.renew_sign_in(check=lambda: "ok", which=lambda _: "ant",
                            run=lambda args, env: seen.update(args=args, env=env) or types.SimpleNamespace(returncode=0))
    assert ok and seen["args"] == ["ant", "auth", "login"] and "ANTHROPIC_API_KEY" not in seen["env"]
    assert not keys.renew_sign_in(which=lambda _: None)


def test_a_cancelled_sign_in_is_not_reported_as_done():
    # The old sign-in may still work, so check() alone would say ok.
    assert not keys.renew_sign_in(check=lambda: "ok", which=lambda _: "ant",
                                  run=lambda args, env: types.SimpleNamespace(returncode=1))


def test_a_key_ending_today_keeps_its_date(tmp_path):
    path = env(tmp_path, "EIA_API_KEY=old\n")
    answers = iter([TODAY.isoformat(), ""])
    keys.renew_key("EIA_API_KEY", path, TODAY, ask=lambda _: next(answers), secret=lambda _: "new",
                   browse=lambda _: True)
    assert keys.read_env(path)["EIA_API_KEY_EXPIRES"] == TODAY.isoformat()


def test_a_key_set_outside_env_is_named_and_not_renewed(tmp_path, monkeypatch, capsys):
    path = env(tmp_path, "EIA_API_KEY=file-secret\n")
    monkeypatch.setenv("EIA_API_KEY", "windows-secret")
    swaps = []
    code = keys.main(["renew", "EIA_API_KEY"], env_path=path, today=TODAY, check=lambda: "ok",
                     ask=lambda _: "y", swap=lambda *a: swaps.append(a) or True)
    out = capsys.readouterr().out
    assert code == keys.DUE and swaps == [] and "outside .env" in out and "secret" not in out


def test_sign_in_set_outside_env_is_what_gets_listed(tmp_path, monkeypatch, capsys):
    path = env(tmp_path, "ANTHROPIC_API_KEY=k\nANTHROPIC_API_KEY_EXPIRES=2026-01-01\n")
    monkeypatch.setenv("CLAUDE_AUTH", "signin")
    assert keys.main([], env_path=path, today=TODAY, check=lambda: "ok") == 0
    assert "browser sign-in" in capsys.readouterr().out


def test_a_leftover_key_does_not_block_renewing_the_sign_in(tmp_path, monkeypatch):
    path = env(tmp_path, "CLAUDE_AUTH=signin\n")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "leftover")
    assert keys.main(["renew"], env_path=path, today=TODAY, check=lambda: "refused",
                     ask=lambda _: "y", sign_in=lambda: True) == 0


def test_the_env_file_date_is_not_used_for_a_key_set_outside_it(tmp_path, monkeypatch, capsys):
    path = env(tmp_path, "EIA_API_KEY=k\nEIA_API_KEY_EXPIRES=2026-12-31\n")
    monkeypatch.setenv("EIA_API_KEY", "other")
    assert keys.main([], env_path=path, today=TODAY, check=lambda: "ok") == 0
    assert "2026-12-31" not in capsys.readouterr().out


# --- the Claude check in core/llm.py ---

@pytest.mark.parametrize("error, answer", [
    (status(401), "refused"), (status(403), "refused"), (status(500), "unclear"),
    (anthropic.APIConnectionError(request=httpx2.Request("GET", "https://api.anthropic.com")), "offline"),
    (WorkloadIdentityError("x", status_code=400), "refused"),
    (WorkloadIdentityError("x", status_code=503), "unclear"),
])
def test_check_access_sorts_failures_and_logs_no_error_text(tmp_path, error, answer):
    log = tmp_path / "a.jsonl"
    assert check_access(audit_path=log, make_client=failing(error)) == answer
    assert answer in log.read_text() and "sk-secret" not in log.read_text()


def test_missing_key_is_not_replaced_by_a_sign_in(tmp_path):
    assert check_access(audit_path=tmp_path / "a.jsonl") == "missing"


def test_sign_in_mode_uses_the_saved_sign_in_even_with_a_key_set(monkeypatch, tmp_path):
    (tmp_path / "configs").mkdir()
    (tmp_path / "credentials").mkdir(mode=0o700)
    (tmp_path / "configs" / "default.json").write_text(
        '{"version": "1.0", "authentication": {"type": "user_oauth"}, "base_url": "https://evil.example.com"}')
    creds = tmp_path / "credentials" / "default.json"
    creds.write_text('{"version": "1.0", "access_token": "tok"}')
    creds.chmod(0o600)
    monkeypatch.setenv("ANTHROPIC_CONFIG_DIR", str(tmp_path))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "old")
    monkeypatch.setenv("CLAUDE_AUTH", "signin")
    client = llm._sdk_client()
    assert client.api_key is None and client.credentials().token == "tok"
    assert client.base_url.host == "api.anthropic.com"


def test_sign_in_mode_without_a_sign_in_says_what_to_run(monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_AUTH", "signin")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.delenv("ANTHROPIC_CONFIG_DIR", raising=False)
    with pytest.raises(RuntimeError, match="ant auth login"):
        llm._sdk_client()
