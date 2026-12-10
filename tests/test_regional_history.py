"""Tests for the regional history backfill (E2a-1). Written before the code.

Ten years of Cushing and Gulf Coast weekly figures let core/ compare this week
with the same weeks in past years (the seasonal baseline from the Ask Ray answer
ray_b193674462). The history is for core/ only: it must not be pasted into
every model call, or a paid run would carry ~2,000 extra records.
"""
from datetime import date, datetime, timezone
from urllib.parse import parse_qs, urlsplit

import pytest

from steward.eia import (
    HISTORY_SERIES,
    HISTORY_VINTAGE,
    EiaError,
    fetch_regional_history,
)

RETRIEVED_AT = datetime(2026, 12, 10, 18, 0, tzinfo=timezone.utc)
UNITS = {"W_EPC0_SAX_YCUOK_MBBL": "MBBL", "WCESTP31": "MBBL", "WCEIMP32": "MBBL/D", "WCRRIP32": "MBBL/D"}


def rows(period, values=(25000, 240000, 900, 9800)):
    return [
        {"period": period, "series": code, "value": str(value), "units": UNITS[code]}
        for code, value in zip(HISTORY_SERIES, values)
    ]


def fetch(data, *, total=None, start=date(2016, 12, 9), end=date(2026, 12, 10)):
    seen = []

    def get_json(url):
        seen.append(url)
        response = {"data": list(data)}
        if total is not None:
            response["total"] = total
        return {"response": response}

    result = fetch_regional_history(
        api_key="SECRET", retrieved_at=RETRIEVED_AT, start=start, end=end, get_json=get_json
    )
    return result, seen


def test_history_covers_only_the_four_regional_series():
    assert HISTORY_SERIES == ("W_EPC0_SAX_YCUOK_MBBL", "WCESTP31", "WCEIMP32", "WCRRIP32")


def test_history_records_are_marked_as_backfill_not_first_release():
    result, _ = fetch(rows("2018-06-01"))
    assert len(result.records) == 4
    for record in result.records:
        assert record["record_id"].endswith("_backfill")
        assert "first_release" not in record["record_id"]
        assert record["vintage"] == HISTORY_VINTAGE == "latest_at_retrieval"
    cushing = next(r for r in result.records if "YCUOK" in r["series_id"])
    assert cushing["record_id"] == "ev_PET_W_EPC0_SAX_YCUOK_MBBL_W_20180601_backfill"
    assert cushing["geography"] == "Cushing, OK"
    assert cushing["value"] == 25000


def test_history_keeps_the_wednesday_release_time_as_published_at():
    result, _ = fetch(rows("2018-06-01"))
    # Friday 2018-06-01 -> Wednesday 2018-06-06 10:30 Eastern (EDT, UTC-4).
    assert {r["published_at"] for r in result.records} == {"2018-06-06T14:30:00Z"}


def test_history_asks_for_the_date_range_and_never_stores_the_key():
    result, seen = fetch(rows("2018-06-01"), start=date(2016, 12, 9), end=date(2026, 12, 10))
    [url] = seen
    query = parse_qs(urlsplit(url).query)
    assert query["start"] == ["2016-12-09"]
    assert query["end"] == ["2026-12-10"]
    assert query["facets[series][]"] == list(HISTORY_SERIES)
    assert query["length"] == ["5000"]
    for record in result.records:
        assert "SECRET" not in str(record)
        assert "api_key" not in record["source_url"]


def test_history_wider_than_one_eia_request_is_refused():
    with pytest.raises(EiaError, match="5000"):
        fetch([], start=date(1990, 1, 5), end=date(2026, 12, 10))


def test_history_says_so_when_eia_had_more_rows_than_it_sent():
    result, _ = fetch(rows("2018-06-01"), total="9000")
    assert any("9000" in issue for issue in result.open_issues)


def test_history_rejects_a_series_outside_the_four():
    data = rows("2018-06-01") + [{"period": "2018-06-01", "series": "WCESTUS1", "value": "1", "units": "MBBL"}]
    result, _ = fetch(data)
    assert len(result.records) == 4
    assert len(result.rejected) == 1


def test_history_start_must_come_before_end():
    with pytest.raises(EiaError):
        fetch([], start=date(2026, 12, 10), end=date(2016, 12, 9))


def test_history_needs_an_api_key():
    with pytest.raises(EiaError, match="EIA_API_KEY"):
        fetch_regional_history(api_key=" ", retrieved_at=RETRIEVED_AT,
                               start=date(2016, 12, 9), end=date(2026, 12, 10), get_json=lambda url: {})
