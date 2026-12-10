"""Tests for steward/weekly_estimates.py. Written before the code.

The owner types two numbers a week into config/weekly_estimates.yaml (usually
through `python -m run.enter_estimates`): the API weekly crude stock change
and the consensus for EIA's crude stock change, both in million barrels as the
free calendars show them.
"""
from datetime import datetime, timezone

import pytest

from steward.weekly_estimates import load_weekly_estimates

NOW = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)
API_URL = "https://www.investing.com/economic-calendar/api-weekly-crude-stock-656"
CONSENSUS_URL = "https://www.investing.com/economic-calendar/eia-crude-oil-inventories-75"

TWO = f"""\
estimates:
  - {{week_ending: 2026-12-11, figure: api, change_mbbl: -2.1, entered_at: "2026-12-15T22:05:00Z", source_url: "{API_URL}"}}
  - {{week_ending: 2026-12-11, figure: consensus, change_mbbl: -1.5, entered_at: "2026-12-15T22:05:00Z", source_url: "{CONSENSUS_URL}"}}
"""


def load(tmp_path, text):
    path = tmp_path / "weekly_estimates.yaml"
    path.write_text(text, encoding="utf-8")
    return load_weekly_estimates(path, retrieved_at=NOW)


def test_two_entries_become_two_records_in_thousand_barrels(tmp_path):
    result = load(tmp_path, TWO)
    assert result.rejected == []
    api, consensus = result.records
    assert api["record_id"] == "ev_API_WSR_CRUDE_20261211"
    assert api["source"] == "API"
    assert api["series_id"] == "API.WSR.CRUDE_STOCK_CHANGE"
    assert api["value"] == -2100
    assert api["unit"] == "thousand barrels"
    assert api["observation_period"] == {"start": "2026-12-05", "end": "2026-12-11"}
    assert api["source_url"] == API_URL
    assert consensus["record_id"] == "ev_CONSENSUS_EIA_CRUDE_20261211"
    assert consensus["series_id"] == "CONSENSUS.PET.WCESTUS1.W.CHANGE"
    assert consensus["value"] == -1500
    assert consensus["observation_type"] == "estimate"


def test_the_entry_time_is_the_publication_time(tmp_path):
    """The only moment we can prove the number was known is when it was typed."""
    api, _ = load(tmp_path, TWO).records
    assert api["published_at"] == "2026-12-15T22:05:00Z"
    assert api["retrieved_at"] == "2026-12-16T12:00:00Z"
    assert "unit_converted" in api["quality_flags"]


def test_a_missing_or_empty_file_means_no_estimates(tmp_path):
    assert load_weekly_estimates(tmp_path / "none.yaml", retrieved_at=NOW).records == []
    assert load(tmp_path, "estimates:\n").records == []


@pytest.mark.parametrize("old, new, reason", [
    ("week_ending: 2026-12-11, figure: api", "week_ending: 2026-12-15, figure: api", "Friday"),
    ("figure: api", "figure: rumor", "figure"),
    ("change_mbbl: -2.1", "change_mbbl: lots", "change_mbbl"),
    ("change_mbbl: -2.1", "change_mbbl: -80", "change_mbbl"),
    ('entered_at: "2026-12-15T22:05:00Z", source_url: "https://www.investing.com/economic-calendar/api',
     'entered_at: "2026-12-15T22:05:00", source_url: "https://www.investing.com/economic-calendar/api', "timezone"),
    ('entered_at: "2026-12-15T22:05:00Z", source_url: "https://www.investing.com/economic-calendar/api',
     'entered_at: "2026-12-17T22:05:00Z", source_url: "https://www.investing.com/economic-calendar/api', "future"),
    ("https://www.investing.com/economic-calendar/api", "http://www.investing.com/economic-calendar/api", "https"),
])
def test_a_bad_entry_is_rejected_with_a_reason(tmp_path, old, new, reason):
    assert old in TWO
    result = load(tmp_path, TWO.replace(old, new, 1))
    [row] = result.rejected
    assert row["entry"].endswith(" api") or row["entry"].endswith(" rumor")
    assert reason in row["reason"]
    assert [r["record_id"] for r in result.records] == ["ev_CONSENSUS_EIA_CRUDE_20261211"]


def test_the_same_figure_twice_for_one_week_is_rejected(tmp_path):
    lines = TWO.splitlines()
    result = load(tmp_path, "\n".join([*lines, lines[1].replace("-2.1", "-2.4")]) + "\n")
    assert len(result.records) == 2
    [row] = result.rejected
    assert "already" in row["reason"]
