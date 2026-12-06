"""Tests for `python -m run`. Written before run/main.py."""
from datetime import datetime, timezone
from decimal import Decimal

from store import Store
from steward.result import StewardResult

NOW = datetime(2026, 12, 6, 16, 0, tzinfo=timezone.utc)
QUESTION = "Will US crude stocks draw over the next 2 to 10 days?"


def eia_record():
    return {
        "record_id": "ev_PET_WCESTUS1_W_20261127_first_release",
        "source": "EIA",
        "series_id": "PET.WCESTUS1.W",
        "observation_type": "stock",
        "value": 419800,
        "unit": "thousand barrels",
        "observation_period": {"start": "2026-11-27", "end": "2026-11-27"},
        "published_at": "2026-12-02T15:30:00Z",
        "retrieved_at": "2026-12-06T16:00:00Z",
        "vintage": "first_release",
        "quality_flags": ["ok"],
    }


def cftc_record():
    return {
        "record_id": "ev_CFTC_067651_MM_LONG_20261201_first_release",
        "source": "CFTC",
        "series_id": "CFTC.DISAGG.FUT.067651.MM_LONG",
        "observation_type": "position",
        "value": 40,
        "unit": "contracts",
        "observation_period": {"start": "2026-12-01", "end": "2026-12-01"},
        "published_at": "2026-12-04T20:30:00Z",
        "retrieved_at": "2026-12-06T16:00:00Z",
        "vintage": "first_release",
        "quality_flags": ["ok"],
        "contract": {"exchange": "NYMEX", "root": "CL"},
    }


class Fetch:
    def __init__(self, result):
        self.result = result
        self.calls = []

    def __call__(self, **kwargs):
        self.calls.append(kwargs)
        return self.result


class Boom:
    """A client whose first call fails. weekly_run turns that into a decision."""

    def __init__(self):
        self.calls = 0
        self.messages = self

    def create(self, **kwargs):
        self.calls += 1
        raise RuntimeError("model offline")


def env_file(tmp_path, **values):
    path = tmp_path / ".env"
    lines = [f"{key}={value}" for key, value in values.items()]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def test_env_file_loads_keys_and_does_not_override(tmp_path):
    from run.main import load_env_file

    path = tmp_path / ".env"
    path.write_text(
        "\n# comment\nEIA_API_KEY=from-file\nANTHROPIC_API_KEY=\"sk-test\"\n"
        "export CFTC_APP_TOKEN='app-token'\n\nnot a pair\n",
        encoding="utf-8",
    )
    environ = {"EIA_API_KEY": "already"}
    load_env_file(path, environ)
    assert environ["EIA_API_KEY"] == "already"
    assert environ["ANTHROPIC_API_KEY"] == "sk-test"
    assert environ["CFTC_APP_TOKEN"] == "app-token"


def test_missing_env_file_leaves_the_environment_alone(tmp_path):
    from run.main import load_env_file

    environ = {}
    load_env_file(tmp_path / "missing.env", environ)
    assert environ == {}


def test_builtin_fetchers_are_the_stewards_that_use_the_gateway():
    from steward.cftc import fetch_crude_oil_cot
    from steward.eia import fetch_weekly_crude_stocks
    from run.main import fetch_cftc, fetch_eia

    assert fetch_eia is fetch_weekly_crude_stocks
    assert fetch_cftc is fetch_crude_oil_cot


def test_run_saves_evidence_and_prints_the_swing_decision(tmp_path, capsys):
    from run.main import main
    from run.weekly import weekly_run

    eia = Fetch(StewardResult(records=[eia_record()]))
    cftc = Fetch(StewardResult(records=[cftc_record()]))
    client = Boom()
    seen = {}

    def run_week(**kwargs):
        seen.update(kwargs)
        return weekly_run(**kwargs)

    code = main(
        ["--store", str(tmp_path / "research.db")],
        env_path=env_file(tmp_path, EIA_API_KEY="eia-key", CFTC_APP_TOKEN="cftc-token"),
        environ={},
        fetch_eia=eia,
        fetch_cftc=cftc,
        run_week=run_week,
        client_factory=lambda: client,
        now=NOW,
    )
    printed = capsys.readouterr().out

    assert code == 0
    assert eia.calls == [{"api_key": "eia-key", "retrieved_at": NOW}]
    assert cftc.calls == [{"retrieved_at": NOW, "app_token": "cftc-token"}]
    assert seen["track"] == "swing"
    assert seen["question"] == QUESTION
    assert seen["as_of"] == NOW
    assert seen["client"] is client
    assert client.calls == 1
    with Store(tmp_path / "research.db") as store:
        ids = {record["record_id"] for record in store.evidence()}
    assert ids == {
        "ev_PET_WCESTUS1_W_20261127_first_release",
        "ev_CFTC_067651_MM_LONG_20261201_first_release",
    }
    assert "Decision: insufficient_evidence" in printed
    assert "orchestrator call failed: model offline" in printed
    assert "Estimated model cost: $1.67" in printed
    assert "eia-key" not in printed
    assert "cftc-token" not in printed


def test_blank_cftc_token_is_omitted(tmp_path, capsys):
    from run.main import main

    eia = Fetch(StewardResult(records=[eia_record()]))
    cftc = Fetch(StewardResult())

    main(
        ["--dry-run", "--store", str(tmp_path / "research.db")],
        env_path=env_file(tmp_path, EIA_API_KEY="eia-key", CFTC_APP_TOKEN="  "),
        environ={},
        fetch_eia=eia,
        fetch_cftc=cftc,
        now=NOW,
    )
    assert cftc.calls == [{"retrieved_at": NOW, "app_token": None}]
    capsys.readouterr()


def test_dry_run_skips_every_model_call(tmp_path, capsys):
    from run.main import main

    eia = Fetch(StewardResult(records=[eia_record()]))
    cftc = Fetch(StewardResult(records=[cftc_record()]))

    def explode(**kwargs):
        raise AssertionError("weekly_run was called")

    def no_client():
        raise AssertionError("a model client was built")

    code = main(
        ["--dry-run", "--store", str(tmp_path / "research.db")],
        env_path=env_file(tmp_path, EIA_API_KEY="eia-key"),
        environ={},
        fetch_eia=eia,
        fetch_cftc=cftc,
        run_week=explode,
        client_factory=no_client,
        now=NOW,
    )
    printed = capsys.readouterr().out

    assert code == 0
    assert eia.calls and cftc.calls
    with Store(tmp_path / "research.db") as store:
        assert len(store.evidence()) == 2
    assert "Decision: not run" in printed
    assert "no model was called" in printed
    assert "Estimated model cost: $0.00" in printed


def test_second_run_keeps_the_stored_record(tmp_path, capsys):
    from run.main import main

    def once(argv):
        return main(
            argv,
            env_path=env_file(tmp_path, EIA_API_KEY="eia-key"),
            environ={},
            fetch_eia=Fetch(StewardResult(records=[eia_record()])),
            fetch_cftc=Fetch(StewardResult()),
            run_week=explode_run,
            client_factory=explode_client,
            now=NOW,
        )

    def explode_run(**kwargs):
        raise AssertionError("weekly_run was called")

    def explode_client():
        raise AssertionError("a model client was built")

    store_arg = ["--dry-run", "--store", str(tmp_path / "research.db")]
    assert once(store_arg) == 0
    assert once(store_arg) == 0
    with Store(tmp_path / "research.db") as store:
        assert len(store.evidence()) == 1
    printed = capsys.readouterr().out
    assert "already in the store" in printed


def test_no_public_evidence_does_not_call_a_model(tmp_path, capsys):
    from run.main import main
    from run.weekly import weekly_run

    future = eia_record()
    future["published_at"] = "2026-12-09T15:30:00Z"
    seen = {}

    def run_week(**kwargs):
        seen.update(kwargs)
        return weekly_run(**kwargs)

    def no_client():
        raise AssertionError("a model client was built")

    code = main(
        ["--store", str(tmp_path / "research.db")],
        env_path=env_file(tmp_path, EIA_API_KEY="eia-key"),
        environ={},
        fetch_eia=Fetch(StewardResult(records=[future])),
        fetch_cftc=Fetch(StewardResult()),
        run_week=run_week,
        client_factory=no_client,
        now=NOW,
    )
    printed = capsys.readouterr().out
    assert code == 0
    assert seen["track"] == "swing"
    assert seen["client"] is None
    assert "Decision: insufficient_evidence" in printed
    assert "Estimated model cost: $0.00" in printed


def test_missing_eia_key_stops_before_the_network(tmp_path, capsys):
    from run.main import main

    def explode(**kwargs):
        raise AssertionError("fetch was called")

    code = main(
        ["--store", str(tmp_path / "research.db")],
        env_path=env_file(tmp_path, ANTHROPIC_API_KEY="sk-test"),
        environ={},
        fetch_eia=explode,
        fetch_cftc=explode,
        now=NOW,
    )
    error = capsys.readouterr().err
    assert code == 1
    assert "EIA_API_KEY" in error
    assert "sk-test" not in error


def test_module_entry_points_at_main():
    import run.__main__ as entry
    from run.main import main

    assert entry.main is main


def test_swing_cost_helper_matches_the_six_calls():
    from run.main import swing_models
    from core.cost import estimate_run_cost_usd

    models = swing_models()
    assert models.count("claude-opus-5-5") == 4
    assert models.count("claude-sonnet-5-5") == 2
    assert estimate_run_cost_usd(models) == Decimal("1.67")
