"""Tests for `python -m run`. Written before run/main.py."""
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from store import Store
from steward.result import StewardResult

NOW = datetime(2026, 12, 6, 16, 0, tzinfo=timezone.utc)
QUESTION = (
    "Will US commercial crude stocks (EIA weekly series PET.WCESTUS1.W, which excludes the SPR) "
    "draw over the next 2 to 10 days?"
)


@pytest.fixture(autouse=True)
def no_doe_network(monkeypatch):
    """No test here reaches DOE: the default SPR fetch returns nothing."""
    from steward.spr_notices import NoticeResult

    monkeypatch.setattr("run.main.default_fetch_spr", lambda **kwargs: NoticeResult())


@pytest.fixture(autouse=True)
def no_futures_network(monkeypatch):
    """No test here reaches Massive: the default futures fetch returns nothing."""
    monkeypatch.setattr("run.main.default_fetch_futures", lambda **kwargs: StewardResult())


@pytest.fixture(autouse=True)
def no_owner_estimates(monkeypatch, tmp_path):
    """No test here reads the owner's own store/weekly_estimates.yaml."""
    monkeypatch.setattr("run.main.ESTIMATES_PATH", tmp_path / "absent_estimates.yaml")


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
    from steward.eia import fetch_eia_evidence
    from run.main import fetch_cftc, fetch_eia

    assert fetch_eia is fetch_eia_evidence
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
    cftc = Fetch(StewardResult(records=[cftc_record()]))

    code = main(
        ["--dry-run", "--store", str(tmp_path / "research.db")],
        env_path=env_file(tmp_path, EIA_API_KEY="eia-key", CFTC_APP_TOKEN="  "),
        environ={},
        fetch_eia=eia,
        fetch_cftc=cftc,
        now=NOW,
    )
    assert code == 0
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
            fetch_cftc=Fetch(StewardResult(records=[cftc_record()])),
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
        assert len(store.evidence()) == 2
    printed = capsys.readouterr().out
    assert "already in the store" in printed


def _failed_fetch(tmp_path, eia_result, cftc_result, *, dry_run=False):
    """Run main. A model call or a weekly run is a failure."""
    from run.main import main

    called = {"run": False, "client": False}

    def run_week(**kwargs):
        called["run"] = True
        raise AssertionError("weekly_run was called")

    def no_client():
        called["client"] = True
        raise AssertionError("a model client was built")

    argv = ["--store", str(tmp_path / "research.db")]
    if dry_run:
        argv.insert(0, "--dry-run")
    code = main(
        argv,
        env_path=env_file(tmp_path, EIA_API_KEY="eia-key"),
        environ={},
        fetch_eia=Fetch(eia_result),
        fetch_cftc=Fetch(cftc_result),
        run_week=run_week,
        client_factory=no_client,
        now=NOW,
    )
    return code, called


def test_empty_fetch_skips_models_and_exits_with_an_error(tmp_path, capsys):
    code, called = _failed_fetch(
        tmp_path,
        StewardResult(),
        StewardResult(records=[cftc_record()]),
    )
    captured = capsys.readouterr()
    assert code == 1
    assert called == {"run": False, "client": False}
    assert "EIA returned no records." in captured.err
    assert "Decision:" not in captured.out


def test_rejected_row_is_printed_and_skips_models(tmp_path, capsys):
    code, called = _failed_fetch(
        tmp_path,
        StewardResult(
            records=[eia_record()],
            rejected=[{"period": "2026-12-04", "reason": "value is not yet public at retrieved_at"}],
        ),
        StewardResult(records=[cftc_record()]),
    )
    captured = capsys.readouterr()
    assert code == 1
    assert called == {"run": False, "client": False}
    assert "EIA rejected 2026-12-04: value is not yet public at retrieved_at" in captured.err
    with Store(tmp_path / "research.db") as store:
        ids = {record["record_id"] for record in store.evidence()}
    assert "ev_PET_WCESTUS1_W_20261127_first_release" in ids


def test_open_issue_is_printed_and_skips_models(tmp_path, capsys):
    code, called = _failed_fetch(
        tmp_path,
        StewardResult(records=[eia_record()]),
        StewardResult(open_issues=["CFTC returned no rows"]),
    )
    captured = capsys.readouterr()
    assert code == 1
    assert called == {"run": False, "client": False}
    assert "CFTC returned no records." in captured.err
    assert "CFTC: CFTC returned no rows" in captured.err


def test_dry_run_reports_a_bad_fetch_instead_of_success(tmp_path, capsys):
    code, called = _failed_fetch(
        tmp_path,
        StewardResult(records=[eia_record()]),
        StewardResult(),
        dry_run=True,
    )
    captured = capsys.readouterr()
    assert code == 1
    assert called == {"run": False, "client": False}
    assert "CFTC returned no records." in captured.err
    assert "Decision: not run" not in captured.out


def test_a_bad_fetch_does_not_judge_evidence_already_in_the_store(tmp_path, capsys):
    with Store(tmp_path / "research.db") as store:
        store.append_evidence(eia_record())
    code, called = _failed_fetch(
        tmp_path,
        StewardResult(),
        StewardResult(records=[cftc_record()]),
    )
    captured = capsys.readouterr()
    assert code == 1
    assert called == {"run": False, "client": False}
    assert "EIA returned no records." in captured.err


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


def test_run_says_where_rejected_replies_were_saved(tmp_path, capsys):
    from run.main import main
    from run.weekly import WeeklyRun

    seen = {}

    def run_week(**kwargs):
        seen.update(kwargs)
        return WeeklyRun(kwargs["run_id"], [], "insufficient_evidence", None, rejected_replies=1)

    code = main(
        ["--store", str(tmp_path / "research.db")],
        env_path=env_file(tmp_path, EIA_API_KEY="eia-key"),
        environ={},
        fetch_eia=Fetch(StewardResult(records=[eia_record()])),
        fetch_cftc=Fetch(StewardResult(records=[cftc_record()])),
        run_week=run_week,
        client_factory=lambda: Boom(),
        now=NOW,
    )
    printed = capsys.readouterr().out

    assert code == 0
    assert seen["rejected_path"] == tmp_path / "rejected_replies.jsonl"
    assert f"1 rejected model reply was saved to {tmp_path / 'rejected_replies.jsonl'}" in printed


# --- DOE SPR notices typed in by the owner ----------------------------------------

def run_with_notices(tmp_path, notices_text, run_week=None):
    from run.main import main

    path = tmp_path / "spr_notices.yaml"
    path.write_text(notices_text, encoding="utf-8")
    return main(
        ["--store", str(tmp_path / "research.db"), "--dry-run"],
        env_path=env_file(tmp_path, EIA_API_KEY="eia-key"),
        environ={},
        fetch_eia=Fetch(StewardResult(records=[eia_record()])),
        fetch_cftc=Fetch(StewardResult(records=[cftc_record()])),
        spr_notices_path=path,
        now=datetime(2026, 12, 10, 16, 0, tzinfo=timezone.utc),
    )


def test_spr_notices_are_saved_as_evidence_and_events(tmp_path, capsys):
    from tests.test_spr_notices import NOTICE

    assert run_with_notices(tmp_path, NOTICE) == 0
    with Store(tmp_path / "research.db") as store:
        assert "ev_DOE_SPR_2026_101" in [r["record_id"] for r in store.evidence()]
        [event] = store.events()
        assert event["event_id"] == "evt_2026_101"
        assert event["status"] == "effective"


def test_a_second_run_with_the_same_notices_adds_nothing(tmp_path, capsys):
    from tests.test_spr_notices import NOTICE

    assert run_with_notices(tmp_path, NOTICE) == 0
    assert run_with_notices(tmp_path, NOTICE) == 0
    with Store(tmp_path / "research.db") as store:
        assert len(store.event_snapshots("evt_2026_101")) == 1


def test_a_new_status_entry_adds_a_snapshot(tmp_path, capsys):
    from tests.test_spr_notices import NOTICE

    assert run_with_notices(tmp_path, NOTICE.replace(
        '      - {at: "2026-12-01T14:00:00Z", status: effective}\n', "")) == 0
    assert run_with_notices(tmp_path, NOTICE) == 0
    with Store(tmp_path / "research.db") as store:
        assert [s["status"] for s in store.event_snapshots("evt_2026_101")] == ["enacted", "effective"]


def test_editing_a_saved_notice_is_reported_not_applied(tmp_path, capsys):
    from tests.test_spr_notices import NOTICE

    assert run_with_notices(tmp_path, NOTICE) == 0
    capsys.readouterr()
    assert run_with_notices(tmp_path, NOTICE.replace("volume_kbbl: 10000", "volume_kbbl: 12000")) == 1
    err = capsys.readouterr().err
    assert "evt_2026_101" in err and "changed" in err
    with Store(tmp_path / "research.db") as store:
        [record] = [r for r in store.evidence() if r["record_id"] == "ev_DOE_SPR_2026_101"]
        assert record["value"] == 10000


def test_a_bad_notice_is_printed_and_the_run_stops(tmp_path, capsys):
    from tests.test_spr_notices import NOTICE

    assert run_with_notices(tmp_path, NOTICE.replace("action: sale", "action: banana")) == 1
    assert "SPR notices rejected evt_2026_101" in capsys.readouterr().err



# --- DOE SPR postings fetched from www.spr.doe.gov ------------------------------

def run_with_postings(tmp_path, result):
    from run.main import main

    return main(
        ["--store", str(tmp_path / "research.db"), "--dry-run"],
        env_path=env_file(tmp_path, EIA_API_KEY="eia-key"),
        environ={},
        fetch_eia=Fetch(StewardResult(records=[eia_record()])),
        fetch_cftc=Fetch(StewardResult(records=[cftc_record()])),
        fetch_spr=lambda **kwargs: result,
        spr_notices_path=tmp_path / "none.yaml",
        now=datetime(2026, 12, 10, 16, 0, tzinfo=timezone.utc),
    )


def fetched(at="2026-12-10T16:00:00Z", award=True):
    from steward.spr_notices import NoticeResult

    posting = {
        "record_id": "ev_DOE_SPR_2027_000001_posting", "source": "DOE", "series_id": "DOE.SPR.EXCHANGE.POSTING",
        "observation_type": "document", "value": "FY27 SPR Oil Release No. 1", "unit": "posting",
        "observation_period": {"start": at[:10], "end": at[:10]}, "published_at": at, "retrieved_at": at,
        "vintage": "first_release", "quality_flags": ["ok"],
    }
    records = [posting]
    if award:
        records.append(dict(posting, record_id="ev_DOE_SPR_2027_000001_award_20261028",
                            series_id="DOE.SPR.EXCHANGE.AWARDED", observation_type="quantity",
                            value=16750, unit="thousand barrels",
                            observation_period={"start": "2026-10-28", "end": "2026-10-28"}))
    event = {
        "event_id": "evt_2027_000001", "title": "FY27 SPR Oil Release No. 1", "instrument": "spr_release",
        "status": "enacted" if award else "proposed", "disruption_type": "none",
        "primary_sources": [r["record_id"] for r in records],
        "history": [{"at": at, "status": "enacted" if award else "proposed",
                     "source_record": records[-1]["record_id"]}],
    }
    return NoticeResult(records=records, events=[event], warnings=[])


def test_fetched_spr_postings_are_saved(tmp_path, capsys):
    assert run_with_postings(tmp_path, fetched()) == 0
    with Store(tmp_path / "research.db") as store:
        assert "ev_DOE_SPR_2027_000001_award_20261028" in [r["record_id"] for r in store.evidence()]
        [event] = store.events()
        assert event["status"] == "enacted"


def test_the_same_posting_next_run_adds_no_snapshot(tmp_path, capsys):
    assert run_with_postings(tmp_path, fetched("2026-12-10T16:00:00Z")) == 0
    assert run_with_postings(tmp_path, fetched("2026-12-17T16:00:00Z")) == 0
    with Store(tmp_path / "research.db") as store:
        assert len(store.event_snapshots("evt_2027_000001")) == 1
        # The first time it was seen stays its publication time.
        [award] = [r for r in store.evidence() if r["record_id"].endswith("_award_20261028")]
        assert award["published_at"] == "2026-12-10T16:00:00Z"


def test_an_award_appearing_later_extends_the_history(tmp_path, capsys):
    assert run_with_postings(tmp_path, fetched("2026-12-10T16:00:00Z", award=False)) == 0
    assert run_with_postings(tmp_path, fetched("2026-12-17T16:00:00Z", award=True)) == 0
    with Store(tmp_path / "research.db") as store:
        snapshots = store.event_snapshots("evt_2027_000001")
        assert [s["status"] for s in snapshots] == ["proposed", "enacted"]
        latest = snapshots[-1]
        assert [h["at"] for h in latest["history"]] == ["2026-12-10T16:00:00Z", "2026-12-17T16:00:00Z"]
        assert "ev_DOE_SPR_2027_000001_award_20261028" in latest["primary_sources"]


def test_spr_warnings_are_printed_and_the_run_goes_on(tmp_path, capsys):
    result = fetched()
    result.warnings.append("FY27 SPR Oil Release No. 1: delivery window could not be read")
    assert run_with_postings(tmp_path, result) == 0
    assert "SPR postings: FY27 SPR Oil Release No. 1: delivery window could not be read" in capsys.readouterr().err


# --- API and consensus figures typed in by the owner ---------------------------

def run_with_estimates(tmp_path, text):
    from run.main import main

    path = tmp_path / "weekly_estimates.yaml"
    path.write_text(text, encoding="utf-8")
    return main(
        ["--store", str(tmp_path / "research.db"), "--dry-run"],
        env_path=env_file(tmp_path, EIA_API_KEY="eia-key"),
        environ={},
        fetch_eia=Fetch(StewardResult(records=[eia_record()])),
        fetch_cftc=Fetch(StewardResult(records=[cftc_record()])),
        spr_notices_path=tmp_path / "no_notices.yaml",
        estimates_path=path,
        now=datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc),
    )


def test_typed_estimates_are_saved_as_evidence(tmp_path, capsys):
    from tests.test_weekly_estimates import TWO

    assert run_with_estimates(tmp_path, TWO) == 0
    assert run_with_estimates(tmp_path, TWO) == 0
    with Store(tmp_path / "research.db") as store:
        ids = [r["record_id"] for r in store.evidence()]
    assert ids.count("ev_API_WSR_CRUDE_20261211") == 1
    assert "ev_CONSENSUS_EIA_CRUDE_20261211" in ids


def test_editing_a_saved_estimate_is_reported_not_applied(tmp_path, capsys):
    from tests.test_weekly_estimates import TWO

    assert run_with_estimates(tmp_path, TWO) == 0
    capsys.readouterr()
    assert run_with_estimates(tmp_path, TWO.replace("change_mbbl: -2.1", "change_mbbl: -2.4")) == 1
    err = capsys.readouterr().err
    assert "2026-12-11 api" in err and "changed" in err
    with Store(tmp_path / "research.db") as store:
        [record] = [r for r in store.evidence() if r["record_id"] == "ev_API_WSR_CRUDE_20261211"]
    assert record["value"] == -2100


def test_a_bad_estimate_is_printed_and_the_run_stops(tmp_path, capsys):
    from tests.test_weekly_estimates import TWO

    assert run_with_estimates(tmp_path, TWO.replace("figure: api", "figure: rumor")) == 1
    assert "Weekly estimates rejected 2026-12-11 rumor" in capsys.readouterr().err


# --- CL futures settlements from Massive ---------------------------------------

def run_with_futures(tmp_path, result, **keys):
    from run.main import main

    fetch = Fetch(result)
    code = main(
        ["--store", str(tmp_path / "research.db"), "--dry-run"],
        env_path=env_file(tmp_path, EIA_API_KEY="eia-key", **keys),
        environ={},
        fetch_eia=Fetch(StewardResult(records=[eia_record()])),
        fetch_cftc=Fetch(StewardResult(records=[cftc_record()])),
        spr_notices_path=tmp_path / "no_notices.yaml",
        fetch_futures=fetch,
        now=datetime(2026, 12, 10, 23, 0, tzinfo=timezone.utc),
    )
    return code, fetch


def futures_result():
    from tests.test_futures_steward import fetch

    return fetch()


def test_futures_settlements_are_saved(tmp_path, capsys):
    code, fetch = run_with_futures(tmp_path, futures_result(), MASSIVE_API_KEY="m-key")
    assert code == 0
    assert fetch.calls[0]["api_key"] == "m-key"
    with Store(tmp_path / "research.db") as store:
        ids = [r["record_id"] for r in store.evidence()]
    assert "ev_NYMEX_CL_2027_01_20261209" in ids


def test_without_a_massive_key_the_run_goes_on_without_futures(tmp_path, capsys):
    code, fetch = run_with_futures(tmp_path, futures_result())
    assert code == 0
    assert fetch.calls == []
    assert "MASSIVE_API_KEY is missing" in capsys.readouterr().err


def test_a_futures_problem_is_a_warning_not_a_stop(tmp_path, capsys):
    result = StewardResult(open_issues=["CLH7: HTTP Error 429"], rejected=[{"period": "x", "reason": "bad"}])
    code, _ = run_with_futures(tmp_path, result, MASSIVE_API_KEY="m-key")
    assert code == 0
    err = capsys.readouterr().err
    assert "Futures: CLH7: HTTP Error 429" in err and "Futures rejected x: bad" in err


# --- Ask Ray questions ---------------------------------------------------------


def test_a_run_with_a_mechanism_disagreement_prints_and_saves_an_ask_ray_question(tmp_path, capsys):
    from run.ask_ray import read_ledger
    from run.main import main
    from run.weekly import WeeklyRun

    decision = {"from_agent": "orchestrator", "payload_type": "decision",
                "payload": {"decision": "monitor", "reasons": ["x"], "disagreement_class": "mechanism"}}
    challenge = {"from_agent": "challenger", "payload_type": "challenge",
                 "payload": {"step": 2, "rival_explanation": "Exports rose by 900 kb/d."}}

    def run_week(**kwargs):
        return WeeklyRun(kwargs["run_id"], [challenge, decision], "monitor", None)

    code = main(
        ["--store", str(tmp_path / "research.db")],
        env_path=env_file(tmp_path, EIA_API_KEY="eia-key"),
        environ={},
        fetch_eia=Fetch(StewardResult(records=[eia_record()])),
        fetch_cftc=Fetch(StewardResult(records=[cftc_record()])),
        run_week=run_week,
        client_factory=lambda: Boom(),
        now=NOW,
    )
    printed = capsys.readouterr().out

    assert code == 0
    assert "Ask Ray Answer" in printed
    assert "Strongest rival: Exports rose by [number] kb/d." in printed
    [entry] = read_ledger(tmp_path / "ask_ray.yaml")
    assert entry["status"] == "open"
    assert entry["run_id"].startswith("run_")


def test_a_run_without_a_cause_and_effect_question_prints_none(tmp_path, capsys):
    from run.main import main
    from run.weekly import WeeklyRun

    def run_week(**kwargs):
        return WeeklyRun(kwargs["run_id"], [], "insufficient_evidence", None)

    main(
        ["--store", str(tmp_path / "research.db")],
        env_path=env_file(tmp_path, EIA_API_KEY="eia-key"),
        environ={},
        fetch_eia=Fetch(StewardResult(records=[eia_record()])),
        fetch_cftc=Fetch(StewardResult(records=[cftc_record()])),
        run_week=run_week,
        client_factory=lambda: Boom(),
        now=NOW,
    )
    assert "Ask Ray Answer" not in capsys.readouterr().out
    assert not (tmp_path / "ask_ray.yaml").exists()


def test_new_release_terms_on_a_saved_posting_add_a_snapshot(tmp_path, capsys):
    # Postings saved before release terms existed get them on the next run.
    assert run_with_postings(tmp_path, fetched("2026-12-10T16:00:00Z")) == 0
    later = fetched("2026-12-17T16:00:00Z")
    later.events[0]["spr_terms"] = {"release_type": "exchange", "authority": "unknown",
                                    "earliest_return_month": "2027-04", "latest_return_month": "2029-12"}
    assert run_with_postings(tmp_path, later) == 0
    assert run_with_postings(tmp_path, later) == 0
    with Store(tmp_path / "research.db") as store:
        snapshots = store.event_snapshots("evt_2027_000001")
    assert len(snapshots) == 2
    assert snapshots[-1]["spr_terms"]["earliest_return_month"] == "2027-04"
    assert [h["at"] for h in snapshots[-1]["history"]] == ["2026-12-10T16:00:00Z", "2026-12-17T16:00:00Z"]
