import math
import pytest
from core.seasonal import window_returns, summarize, walk_forward, binomial_tail

def bar(code, year, date, close):
    return {"contract_code": code, "contract_year": str(year), "date": date, "close": str(close)}

ROWS = [
    # contract CLG of year Y+1 traded in December of Y
    bar("clg21", 2021, "2020-12-07", 40.0), bar("clg21", 2021, "2020-12-17", 44.0),
    bar("clg22", 2022, "2021-12-06", 70.0), bar("clg22", 2022, "2021-12-17", 63.0),
    # Entry on a weekend: use next trading day; exit on weekend: use prior trading day
    bar("clg23", 2023, "2022-12-05", 80.0), bar("clg23", 2023, "2022-12-16", 88.0),
    bar("clg23", 2023, "2022-12-19", 99.0),
    bar("clg24", 2024, "2023-12-04", 50.0),  # blank exit -> year skipped
    bar("clg24", 2024, "2023-12-15", ""),
]

def test_window_returns_uses_next_and_prior_trading_days():
    r = window_returns(ROWS, "g", "12-04", "12-17", 2020, 2022, contract_year_offset=1)
    assert [x["year"] for x in r] == [2020, 2021, 2022]
    assert r[0]["entry_date"] == "2020-12-07" and r[0]["exit_date"] == "2020-12-17"
    assert r[0]["pct"] == pytest.approx(10.0)
    assert r[1]["pct"] == pytest.approx(-10.0)
    assert r[2]["exit_date"] == "2022-12-16"
    assert r[2]["pct"] == pytest.approx(10.0)

def test_window_returns_skips_years_with_missing_closes():
    r = window_returns(ROWS, "g", "12-04", "12-15", 2023, 2023, contract_year_offset=1)
    assert r == []

def test_summarize():
    s = summarize([{"pct": 10.0}, {"pct": -5.0}, {"pct": 3.0}, {"pct": 2.0}])
    assert s["n"] == 4 and s["win_rate"] == 0.75
    assert s["mean_pct"] == pytest.approx(2.5) and s["worst_pct"] == -5.0

def test_walk_forward_uses_only_prior_years():
    results = [{"year": 2000 + i, "pct": 1.0} for i in range(12)] + [{"year": 2012, "pct": -1.0}]
    wf = walk_forward(results, min_history=10)
    assert [w["year"] for w in wf] == [2010, 2011, 2012]
    assert wf[0]["p_up"] == pytest.approx(10.5 / 11)  # Laplace-smoothed, only 2000-2009 known
    assert wf[-1]["outcome"] == 0
    assert "brier" in wf[-1]

def test_binomial_tail():
    assert binomial_tail(15, 15, 0.5) == pytest.approx(0.5 ** 15)
    assert binomial_tail(15, 0, 0.5) == pytest.approx(1.0)
    assert binomial_tail(15, 12, 0.5) == pytest.approx(sum(math.comb(15, k) for k in range(12, 16)) / 2**15)
