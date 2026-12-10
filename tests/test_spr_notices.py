"""Tests for steward.spr_notices: DOE SPR notices typed in by the owner. Written before the code.

DOE publishes no feed of SPR sales, exchanges or loans, so the owner copies each
official notice into config/spr_notices.yaml. The steward checks every entry and
turns it into one evidence record (the volume) and one event-ledger entry.
"""
import json
from datetime import datetime, timezone
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

from steward.spr_notices import load_spr_notices

CONTRACTS = Path(__file__).resolve().parents[1] / "contracts"
RETRIEVED_AT = datetime(2026, 12, 10, 16, 0, tzinfo=timezone.utc)

NOTICE = """\
notices:
  - event_id: evt_2026_101
    title: DOE emergency sale of 10 million barrels
    action: sale
    volume_kbbl: 10000
    delivery_start: 2026-12-01
    delivery_end: 2026-12-31
    source_url: https://www.energy.gov/hgeo/opr/example-notice
    history:
      - {at: "2026-11-15T20:00:00Z", status: enacted}
      - {at: "2026-12-01T14:00:00Z", status: effective}
"""


def validator(name):
    schema = json.loads((CONTRACTS / name).read_text())
    return Draft202012Validator(schema, format_checker=FormatChecker())


def load(tmp_path, text=NOTICE):
    path = tmp_path / "spr_notices.yaml"
    path.write_text(text, encoding="utf-8")
    return load_spr_notices(path, retrieved_at=RETRIEVED_AT)


def test_the_event_schema_accepts_spr_release():
    event = {
        "event_id": "evt_2026_101",
        "title": "SPR sale",
        "instrument": "spr_release",
        "status": "rumored",
        "disruption_type": "none",
        "primary_sources": [],
        "history": [],
    }
    assert validator("event.schema.json").is_valid(event)


def test_a_notice_becomes_one_evidence_record_with_the_volume(tmp_path):
    result = load(tmp_path)
    assert result.rejected == []
    [record] = result.records
    assert validator("evidence_record.schema.json").is_valid(record)
    assert record["record_id"] == "ev_DOE_SPR_2026_101"
    assert record["source"] == "DOE"
    assert record["series_id"] == "DOE.SPR.SALE"
    assert record["observation_type"] == "quantity"
    assert record["value"] == 10000
    assert record["unit"] == "thousand barrels"
    assert record["observation_period"] == {"start": "2026-12-01", "end": "2026-12-31"}
    # Point-in-time uses the announcement, the first history entry.
    assert record["published_at"] == "2026-11-15T20:00:00Z"
    assert record["retrieved_at"] == "2026-12-10T16:00:00Z"
    assert record["source_url"] == "https://www.energy.gov/hgeo/opr/example-notice"


def test_a_notice_becomes_one_event_with_its_status_history(tmp_path):
    [event] = load(tmp_path).events
    assert validator("event.schema.json").is_valid(event)
    assert event["event_id"] == "evt_2026_101"
    assert event["instrument"] == "spr_release"
    assert event["status"] == "effective"
    assert event["announced_at"] == "2026-11-15T20:00:00Z"
    assert event["effective_at"] == "2026-12-01T00:00:00Z"
    assert event["disruption_type"] == "none"
    assert event["primary_sources"] == ["ev_DOE_SPR_2026_101"]
    assert event["history"] == [
        {"at": "2026-11-15T20:00:00Z", "status": "enacted", "source_record": "ev_DOE_SPR_2026_101"},
        {"at": "2026-12-01T14:00:00Z", "status": "effective", "source_record": "ev_DOE_SPR_2026_101"},
    ]
    assert event["expected_lags"] == {"delivery_window": "2026-12-01 to 2026-12-31"}


def test_a_missing_file_or_an_empty_list_gives_nothing(tmp_path):
    missing = load_spr_notices(tmp_path / "nope.yaml", retrieved_at=RETRIEVED_AT)
    assert (missing.records, missing.events, missing.rejected) == ([], [], [])
    empty = load(tmp_path, "notices: []\n")
    assert (empty.records, empty.events, empty.rejected) == ([], [], [])
    comments_only = load(tmp_path, "# nothing yet\n")
    assert (comments_only.records, comments_only.events, comments_only.rejected) == ([], [], [])


def reason_for(tmp_path, old, new):
    result = load(tmp_path, NOTICE.replace(old, new))
    assert result.records == [] and result.events == []
    [rejection] = result.rejected
    assert rejection["notice"] == "evt_2026_101"
    return rejection["reason"]


def test_a_link_off_the_official_doe_sites_is_refused(tmp_path):
    reason = reason_for(tmp_path, "https://www.energy.gov/", "https://www.oil-news.example/")
    assert "energy.gov" in reason


def test_a_plain_http_link_is_refused(tmp_path):
    assert "https" in reason_for(tmp_path, "https://www.energy.gov/", "http://www.energy.gov/")


def test_a_time_without_a_timezone_is_refused(tmp_path):
    assert "timezone" in reason_for(tmp_path, '"2026-11-15T20:00:00Z"', '"2026-11-15T20:00:00"')


def test_history_out_of_order_is_refused(tmp_path):
    assert "order" in reason_for(tmp_path, '"2026-12-01T14:00:00Z"', '"2026-11-01T14:00:00Z"')


def test_a_rumour_is_not_an_official_notice(tmp_path):
    assert "rumored" in reason_for(tmp_path, "status: enacted}", "status: rumored}")


def test_delivery_cannot_end_before_it_starts(tmp_path):
    assert "delivery" in reason_for(tmp_path, "delivery_end: 2026-12-31", "delivery_end: 2026-11-30")


def test_volume_must_be_a_positive_number(tmp_path):
    assert "volume" in reason_for(tmp_path, "volume_kbbl: 10000", "volume_kbbl: -5")
    assert "volume" in reason_for(tmp_path, "volume_kbbl: 10000", "volume_kbbl: lots")


def test_only_sales_exchanges_and_loans_are_releases(tmp_path):
    assert "action" in reason_for(tmp_path, "action: sale", "action: purchase")


def test_a_repeated_event_id_is_refused_and_the_first_kept(tmp_path):
    body = NOTICE.split("notices:\n", 1)[1]
    result = load(tmp_path, NOTICE + body)
    assert len(result.records) == 1
    assert result.rejected == [{"notice": "evt_2026_101", "reason": "event_id appears twice in the file"}]


def test_a_bad_notice_does_not_stop_the_good_ones(tmp_path):
    second = NOTICE.split("notices:\n", 1)[1].replace("evt_2026_101", "evt_2026_102").replace(
        "action: sale", "action: banana"
    )
    result = load(tmp_path, NOTICE + second)
    assert [r["record_id"] for r in result.records] == ["ev_DOE_SPR_2026_101"]
    assert [r["notice"] for r in result.rejected] == ["evt_2026_102"]


def test_a_file_that_is_not_a_list_of_notices_is_one_rejection(tmp_path):
    result = load(tmp_path, "notices: hello\n")
    assert result.records == []
    assert result.rejected == [{"notice": None, "reason": "notices must be a list"}]


def test_the_shipped_file_loads_cleanly():
    path = Path(__file__).resolve().parents[1] / "config" / "spr_notices.yaml"
    result = load_spr_notices(path, retrieved_at=RETRIEVED_AT)
    assert result.rejected == []


# --- Release terms ------------------------------------------------------------


def test_a_sale_notice_carries_its_type_and_the_authority_typed_in(tmp_path):
    text = NOTICE.replace("    action: sale\n", "    action: sale\n    authority: emergency\n")
    [event] = load(tmp_path, text).events
    assert validator("event.schema.json").is_valid(event)
    assert event["spr_terms"] == {
        "release_type": "sale",
        "authority": "emergency",
        "earliest_return_month": None,
        "latest_return_month": None,
    }


def test_authority_left_out_is_unknown(tmp_path):
    [event] = load(tmp_path).events
    assert event["spr_terms"]["authority"] == "unknown"


def test_an_unknown_authority_is_refused(tmp_path):
    reason = reason_for(tmp_path, "    action: sale\n", "    action: sale\n    authority: rumour\n")
    assert "authority must be one of" in reason


def test_an_exchange_notice_keeps_its_return_months(tmp_path):
    text = NOTICE.replace("    action: sale\n",
                          "    action: exchange\n    return_start: 2027-04\n    return_end: 2029-12\n")
    [event] = load(tmp_path, text).events
    assert event["spr_terms"]["release_type"] == "exchange"
    assert (event["spr_terms"]["earliest_return_month"], event["spr_terms"]["latest_return_month"]) == (
        "2027-04", "2029-12")


def test_a_sale_cannot_have_return_months(tmp_path):
    reason = reason_for(tmp_path, "    action: sale\n", "    action: sale\n    return_start: 2027-04\n")
    assert "only an exchange or loan" in reason


def test_return_months_must_look_like_a_month_and_be_in_order(tmp_path):
    bad = reason_for(tmp_path, "    action: sale\n", "    action: loan\n    return_start: April 2027\n")
    assert "like 2027-04" in bad
    backwards = reason_for(tmp_path, "    action: sale\n",
                           "    action: loan\n    return_start: 2029-12\n    return_end: 2027-04\n")
    assert "return_end is before return_start" in backwards


def test_the_event_schema_refuses_an_unknown_release_type():
    event = {
        "event_id": "evt_2026_101", "title": "SPR sale", "instrument": "spr_release", "status": "enacted",
        "disruption_type": "none", "primary_sources": ["ev_x"], "history": [],
        "spr_terms": {"release_type": "gift", "authority": "unknown",
                      "earliest_return_month": None, "latest_return_month": None},
    }
    assert not validator("event.schema.json").is_valid(event)
    event["spr_terms"]["release_type"] = "loan"
    assert validator("event.schema.json").is_valid(event)
    event["spr_terms"]["earliest_return_month"] = "2027-4"
    assert not validator("event.schema.json").is_valid(event)
