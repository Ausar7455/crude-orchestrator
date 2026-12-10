"""Tests for `python -m run.backfill`. Written before run/backfill.py.

The command saves years of Cushing and Gulf Coast weekly history into the
append-only store. It never calls a model.
"""
from datetime import date, datetime, timezone

import pytest

from run.backfill import main
from steward.eia import EiaError
from steward.result import StewardResult
from store import Store

NOW = datetime(2026, 12, 10, 18, 0, tzinfo=timezone.utc)


def record(code, friday, suffix="_backfill", vintage="latest_at_retrieval"):
    unit = "thousand barrels" if code in ("W_EPC0_SAX_YCUOK_MBBL", "WCESTP31") else "thousand b/d"
    return {
        "record_id": f"ev_PET_{code}_W_{friday.replace('-', '')}{suffix}",
        "source": "EIA",
        "series_id": f"PET.{code}.W",
        "observation_type": "stock" if unit == "thousand barrels" else "flow",
        "value": 100,
        "unit": unit,
        "observation_period": {"start": friday, "end": friday},
        "published_at": "2026-12-09T15:30:00Z",
        "retrieved_at": "2026-12-10T18:00:00Z",
        "vintage": vintage,
        "quality_flags": ["ok"],
    }


class FakeFetch:
    def __init__(self, result):
        self.result = result
        self.calls = []

    def __call__(self, **kwargs):
        self.calls.append(kwargs)
        return self.result


def run(tmp_path, fetch, *args, environ=None):
    env = {"EIA_API_KEY": "SECRET"} if environ is None else environ
    return main(
        ["--store", str(tmp_path / "research.db"), *args],
        env_path=tmp_path / "absent.env",
        environ=env,
        fetch=fetch,
        now=NOW,
    )


def test_backfill_saves_history_and_asks_for_ten_years_by_default(tmp_path, capsys):
    fetch = FakeFetch(StewardResult(records=[record("WCESTP31", "2018-06-01"), record("WCEIMP32", "2018-06-01")]))
    assert run(tmp_path, fetch) == 0
    [call] = fetch.calls
    assert call["api_key"] == "SECRET"
    assert call["end"] == date(2026, 12, 10)
    assert call["start"] == date(2016, 12, 10)
    assert call["retrieved_at"] == NOW
    with Store(tmp_path / "research.db") as store:
        assert len(store.evidence()) == 2
    out = capsys.readouterr().out
    assert "Saved 2" in out
    assert "SECRET" not in out


def test_backfill_years_can_be_changed(tmp_path):
    fetch = FakeFetch(StewardResult())
    assert run(tmp_path, fetch, "--years", "5") == 0
    assert fetch.calls[0]["start"] == date(2021, 12, 10)


def test_backfill_skips_a_week_the_store_already_has_from_the_weekly_run(tmp_path, capsys):
    with Store(tmp_path / "research.db") as store:
        store.append_evidence(record("WCESTP31", "2026-12-04", suffix="_first_release", vintage="first_release"))
    fetch = FakeFetch(StewardResult(records=[record("WCESTP31", "2026-12-04"), record("WCESTP31", "2026-11-27")]))
    assert run(tmp_path, fetch) == 0
    with Store(tmp_path / "research.db") as store:
        ids = sorted(r["record_id"] for r in store.evidence())
    assert ids == [
        "ev_PET_WCESTP31_W_20261127_backfill",
        "ev_PET_WCESTP31_W_20261204_first_release",
    ]
    assert "1 already stored" in capsys.readouterr().out


def test_running_the_backfill_twice_saves_nothing_new(tmp_path, capsys):
    fetch = FakeFetch(StewardResult(records=[record("WCESTP31", "2018-06-01")]))
    run(tmp_path, fetch)
    capsys.readouterr()
    assert run(tmp_path, fetch) == 0
    assert "Saved 0" in capsys.readouterr().out


def test_backfill_needs_the_eia_key(tmp_path, capsys):
    fetch = FakeFetch(StewardResult())
    assert run(tmp_path, fetch, environ={}) == 1
    assert fetch.calls == []
    assert "EIA_API_KEY" in capsys.readouterr().err


def test_backfill_reports_rejected_rows_and_open_issues(tmp_path, capsys):
    fetch = FakeFetch(StewardResult(
        records=[record("WCESTP31", "2018-06-01")],
        rejected=[{"period": "2018-06-08", "reason": "WCESTP31: missing value"}],
        open_issues=["EIA has 9000 history rows but sent 5000; ask for a shorter range"],
    ))
    assert run(tmp_path, fetch) == 1
    err = capsys.readouterr().err
    assert "missing value" in err
    assert "9000" in err
    with Store(tmp_path / "research.db") as store:
        assert len(store.evidence()) == 1  # what passed is still kept


def test_backfill_prints_an_eia_error_and_fails(tmp_path, capsys):
    def explode(**kwargs):
        raise EiaError("EIA request failed: timeout")

    assert run(tmp_path, explode) == 1
    assert "timeout" in capsys.readouterr().err


@pytest.mark.parametrize("years", ["0", "25"])
def test_backfill_years_must_fit_one_eia_request(tmp_path, years):
    with pytest.raises(SystemExit):
        run(tmp_path, FakeFetch(StewardResult()), "--years", years)


def test_the_default_fetch_is_the_eia_steward():
    import run.backfill
    from steward.eia import fetch_regional_history

    assert run.backfill.fetch_history is fetch_regional_history
