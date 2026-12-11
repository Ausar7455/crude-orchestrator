"""Tests for the regional disruption ledger. Written before the code.

Ask Ray, 2026-12-10 (ray_080a131fb7): fixed, written rules decide which past
weeks were disrupted, never the stock outcome. A Gulf Coast event counts when it
removes at least 5% of the relevant capacity (refining, port or upstream), a
Cushing event at least 10% (pipeline in or out, storage), each for at least 48
hours. Severe: at least 20% or at least 7 days. Exclude the weeks the event
overlaps plus 2 complete weeks after restoration (4 if severe). Routine
maintenance stays in the baseline. Locations are flagged separately.
Ask Ray, 2026-12-10 (ray_d18c792ec3): the year-end tax draw is normal
seasonality; weeks are never dropped because a draw is large.
"""
import json
from datetime import date
from pathlib import Path

import pytest
import yaml
from jsonschema import Draft202012Validator, FormatChecker

from core.disruptions import (
    entries_as_of, excluded_weeks, qualifies, regional_exclusions, sensitivity_exclusions, severe,
)
from steward.regional_disruptions import load_regional_disruptions

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = json.loads((ROOT / "contracts" / "regional_disruption.schema.json").read_text())
VALIDATOR = Draft202012Validator(SCHEMA, format_checker=FormatChecker())


def entry(**changes):
    base = {
        "disruption_id": "dis_2021_001",
        "title": "Hurricane Ida shuts Gulf Coast refineries",
        "location": "gulf_coast",
        "kind": "refinery",
        "cause": "hurricane",
        "capacity_lost_pct": 10,
        "denominator": "PADD 3 operable crude distillation capacity",
        "start": "2021-08-29",
        "restoration": "2021-09-02",
        "evidence_urls": ["https://www.eia.gov/todayinenergy/detail.php?id=49456"],
        "status": "confirmed",
    }
    base.update(changes)
    return base


def fridays(first, count):
    day = date.fromisoformat(first)
    return [date.fromordinal(day.toordinal() + 7 * k).isoformat() for k in range(count)]


# --- schema ---------------------------------------------------------------

def test_the_schema_accepts_a_full_entry():
    assert list(VALIDATOR.iter_errors(entry())) == []
    assert list(VALIDATOR.iter_errors(entry(restoration=None, status="uncertain"))) == []


@pytest.mark.parametrize("change", [
    {"location": "midwest"},
    {"kind": "rail"},
    {"capacity_lost_pct": 120},
    {"capacity_lost_pct": -1},
    {"evidence_urls": []},
    {"status": "maybe"},
    {"disruption_id": "evt_2021_001"},
    {"start": "29 Aug 2021"},
])
def test_the_schema_rejects_bad_fields(change):
    assert list(VALIDATOR.iter_errors(entry(**change))) != []


# --- loader ---------------------------------------------------------------

def write(tmp_path, entries):
    path = tmp_path / "regional_disruptions.yaml"
    path.write_text(yaml.safe_dump({"disruptions": entries}), encoding="utf-8")
    return path


def test_a_missing_file_means_no_disruptions(tmp_path):
    result = load_regional_disruptions(tmp_path / "none.yaml")
    assert result.entries == [] and result.rejected == []


def test_the_shipped_file_loads_cleanly():
    result = load_regional_disruptions(ROOT / "config" / "regional_disruptions.yaml")
    assert result.rejected == []


def test_good_entries_load_and_bad_ones_are_rejected_with_a_reason(tmp_path):
    path = write(tmp_path, [
        entry(),
        entry(disruption_id="dis_2021_002", kind="pipeline_inbound"),  # not a Gulf Coast kind
        entry(disruption_id="dis_2021_003", restoration="2021-08-01"),  # before start
        entry(disruption_id="dis_2021_004", evidence_urls=["http://example.com"]),  # not https
        entry(),  # same id twice
    ])
    result = load_regional_disruptions(path)
    assert [e["disruption_id"] for e in result.entries] == ["dis_2021_001"]
    reasons = {r["disruption"]: r["reason"] for r in result.rejected}
    assert "kind" in reasons["dis_2021_002"]
    assert "restoration" in reasons["dis_2021_003"]
    assert "https" in reasons["dis_2021_004"]
    assert "twice" in reasons["dis_2021_001"]


def test_cushing_kinds_belong_to_cushing(tmp_path):
    path = write(tmp_path, [entry(location="cushing", kind="refinery")])
    assert load_regional_disruptions(path).entries == []
    path = write(tmp_path, [entry(location="cushing", kind="storage")])
    assert len(load_regional_disruptions(path).entries) == 1


# --- rules ------------------------------------------------------------------

def test_thresholds_differ_by_location():
    assert qualifies(entry(capacity_lost_pct=5))
    assert not qualifies(entry(capacity_lost_pct=4.9))
    assert not qualifies(entry(location="cushing", kind="storage", capacity_lost_pct=9))
    assert qualifies(entry(location="cushing", kind="storage", capacity_lost_pct=10))


def test_an_event_must_last_48_hours():
    assert not qualifies(entry(start="2021-08-29", restoration="2021-08-30"))  # one day
    assert qualifies(entry(start="2021-08-29", restoration="2021-08-31"))  # two days


def test_an_ongoing_event_lasts_until_the_as_of_date():
    ongoing = entry(restoration=None)
    assert not qualifies(ongoing, as_of=date(2021, 8, 30))
    assert qualifies(ongoing, as_of=date(2021, 8, 31))
    assert severe(ongoing, as_of=date(2021, 9, 5))


def test_severe_means_20_percent_or_7_days():
    assert not severe(entry(capacity_lost_pct=19, start="2021-08-29", restoration="2021-09-04"))  # 6 days
    assert severe(entry(capacity_lost_pct=20))
    assert severe(entry(capacity_lost_pct=6, start="2021-08-29", restoration="2021-09-05"))  # 7 days


def test_overlapping_weeks_and_two_complete_weeks_after_are_excluded():
    # EIA weeks run Saturday to Friday. Event Sun 2021-08-29 to Thu 2021-09-02,
    # 10%, 4 days: not severe. It overlaps the week ending Fri 2021-09-03; the
    # next two complete weeks end 09-10 and 09-17.
    weeks = fridays("2021-08-20", 6)  # 08-20 .. 09-24
    out = excluded_weeks([entry()], "gulf_coast", weeks)
    assert out == {"2021-09-03": ["dis_2021_001"], "2021-09-10": ["dis_2021_001"],
                   "2021-09-17": ["dis_2021_001"]}


def test_severe_events_exclude_four_weeks_after():
    weeks = fridays("2021-08-20", 9)
    out = excluded_weeks([entry(capacity_lost_pct=25)], "gulf_coast", weeks)
    assert sorted(out) == ["2021-09-03", "2021-09-10", "2021-09-17", "2021-09-24", "2021-10-01"]


def test_a_week_is_complete_only_if_it_starts_after_restoration():
    # Restored on Saturday 2021-09-04, the first day of the week ending 09-10:
    # that week overlaps the event, so the two complete weeks end 09-17 and 09-24.
    weeks = fridays("2021-08-27", 6)
    out = excluded_weeks([entry(restoration="2021-09-04")], "gulf_coast", weeks)
    assert sorted(out) == ["2021-09-03", "2021-09-10", "2021-09-17", "2021-09-24"]


def test_events_that_do_not_qualify_or_are_elsewhere_exclude_nothing():
    weeks = fridays("2021-08-20", 6)
    assert excluded_weeks([entry(capacity_lost_pct=2)], "gulf_coast", weeks) == {}
    assert excluded_weeks([entry()], "cushing", weeks) == {}


def test_uncertain_entries_count_only_when_asked():
    weeks = fridays("2021-08-20", 6)
    unsure = [entry(status="uncertain")]
    assert excluded_weeks(unsure, "gulf_coast", weeks) == {}
    assert len(excluded_weeks(unsure, "gulf_coast", weeks, statuses=("confirmed", "uncertain"))) == 3


def test_an_ongoing_event_excludes_every_week_from_its_start():
    weeks = fridays("2021-08-20", 6)
    out = excluded_weeks([entry(restoration=None)], "gulf_coast", weeks, as_of=date(2021, 9, 24))
    assert sorted(out) == ["2021-09-03", "2021-09-10", "2021-09-17", "2021-09-24"]


def test_overlapping_events_list_every_id():
    weeks = fridays("2021-08-20", 6)
    second = entry(disruption_id="dis_2021_002", kind="port", start="2021-09-01", restoration="2021-09-03")
    out = excluded_weeks([entry(), second], "gulf_coast", weeks)
    assert out["2021-09-03"] == ["dis_2021_001", "dis_2021_002"]


def test_recovery_weeks_follow_the_calendar_not_the_data():
    # The week ending 09-10 is missing from the data: recovery still ends 09-17.
    weeks = [w for w in fridays("2021-08-20", 6) if w != "2021-09-10"]
    out = excluded_weeks([entry()], "gulf_coast", weeks)
    assert sorted(out) == ["2021-09-03", "2021-09-17"]


def test_unquoted_dates_in_the_file_are_read(tmp_path):
    path = tmp_path / "regional_disruptions.yaml"
    path.write_text(
        "disruptions:\n"
        "  - disruption_id: dis_2021_001\n"
        "    title: Test\n"
        "    location: gulf_coast\n"
        "    kind: port\n"
        "    capacity_lost_pct: 8\n"
        "    denominator: PADD 3 crude import capacity\n"
        "    start: 2021-08-29\n"
        "    restoration: null\n"
        "    evidence_urls: [https://www.nhc.noaa.gov/]\n"
        "    status: uncertain\n",
        encoding="utf-8",
    )
    result = load_regional_disruptions(path)
    assert result.rejected == []
    assert result.entries[0]["start"] == "2021-08-29"


# --- E2b-2b: what the seasonal figures receive ----------------------------

def test_entries_are_cut_at_the_as_of_date():
    # An event that had not started is left out; one restored later is ongoing.
    entries = [
        entry(disruption_id="dis_2021_001", start="2021-08-29", restoration="2021-09-20"),
        entry(disruption_id="dis_2021_002", start="2021-10-01", restoration="2021-10-05"),
    ]
    cut = entries_as_of(entries, date(2021, 9, 10))
    assert [e["disruption_id"] for e in cut] == ["dis_2021_001"]
    assert cut[0]["restoration"] is None
    assert entries[0]["restoration"] == "2021-09-20"  # the input is not changed
    assert entries_as_of(entries, date(2022, 1, 1)) == entries


def test_exclusions_come_per_location():
    weeks = fridays("2021-08-20", 8)
    entries = [entry(), entry(disruption_id="dis_2021_002", location="cushing", kind="storage",
                              capacity_lost_pct=12, start="2021-10-01", restoration="2021-10-04")]
    result = regional_exclusions(entries, weeks)
    assert set(result) == {"cushing", "gulf_coast"}
    assert result["gulf_coast"] == excluded_weeks(entries, "gulf_coast", weeks)
    assert result["cushing"] == excluded_weeks(entries, "cushing", weeks)
    assert regional_exclusions([entry(status="uncertain")], weeks) == {"cushing": {}, "gulf_coast": {}}


# --- E2b-2d: sensitivity ---------------------------------------------------
# Ask Ray, 2026-12-10 (ray_08889b2383): two weeks after an offshore-only
# shut-in, four after a refinery or mixed outage, counted from when operations
# were restored; these are conventions, so test shorter and longer tails.

def test_one_recovery_tail_can_replace_the_severity_rule():
    weeks = fridays("2021-08-20", 9)
    assert sorted(excluded_weeks([entry()], "gulf_coast", weeks, recovery_weeks=0)) == ["2021-09-03"]
    assert sorted(excluded_weeks([entry()], "gulf_coast", weeks, recovery_weeks=1)) == ["2021-09-03", "2021-09-10"]
    assert len(excluded_weeks([entry()], "gulf_coast", weeks, recovery_weeks=4)) == 5
    # A severe event follows the tail it is given too.
    assert len(excluded_weeks([entry(capacity_lost_pct=25)], "gulf_coast", weeks, recovery_weeks=2)) == 3
    with pytest.raises(ValueError):
        excluded_weeks([entry()], "gulf_coast", weeks, recovery_weeks=-1)


def test_a_tail_can_depend_on_the_kind_of_outage():
    weeks = fridays("2021-08-20", 9)
    by_kind = {"upstream": 2, "refinery": 4}
    offshore = entry(kind="upstream", capacity_lost_pct=25)  # severe, but offshore: 2 weeks
    assert len(excluded_weeks([offshore], "gulf_coast", weeks, recovery_weeks=by_kind)) == 3
    assert len(excluded_weeks([entry()], "gulf_coast", weeks, recovery_weeks=by_kind)) == 5
    port = entry(kind="port")  # not listed: the severity rule (not severe, 2 weeks)
    assert len(excluded_weeks([port], "gulf_coast", weeks, recovery_weeks=by_kind)) == 3


def test_sensitivity_scenarios_are_named_and_fixed():
    weeks = fridays("2021-08-20", 9)
    entries = [
        entry(),
        entry(disruption_id="dis_2021_002", kind="upstream", capacity_lost_pct=25, storm_landfall=True),
        entry(disruption_id="dis_2021_003", status="uncertain", start="2021-10-04", restoration="2021-10-06"),
    ]
    out = sensitivity_exclusions(entries, weeks)
    assert list(out) == ["confirmed", "confirmed_and_uncertain", "tail_1w", "tail_2w", "tail_4w",
                         "by_kind", "landfall_storms"]
    assert out["confirmed"] == regional_exclusions(entries, weeks)
    assert "2021-10-08" in out["confirmed_and_uncertain"]["gulf_coast"]
    assert "2021-10-08" not in out["confirmed"]["gulf_coast"]
    assert sorted(out["tail_1w"]["gulf_coast"]) == ["2021-09-03", "2021-09-10"]
    # By kind: the refinery entry keeps 4 weeks, so the union runs to 10-01.
    assert max(out["by_kind"]["gulf_coast"]) == "2021-10-01"
    # Only the storm that made landfall, and only its weeks.
    landfall = out["landfall_storms"]["gulf_coast"]
    assert all(ids == ["dis_2021_002"] for ids in landfall.values())
    assert out["landfall_storms"]["cushing"] == {}
