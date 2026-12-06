import json
from pathlib import Path
import pytest
from jsonschema import Draft202012Validator

SCHEMA = json.loads((Path(__file__).parents[1] / "contracts" / "forecast.schema.json").read_text())
V = Draft202012Validator(SCHEMA)

def fc(track, days):
    return {"forecast_id": "fc_test", "logged_at": "2026-12-06T00:00:00Z", "as_of": "2026-12-05T22:00:00Z",
            "statement": "x", "event_definition": {"series_id": "s", "operator": ">", "threshold": 0, "unit": "usd"},
            "probability": 0.6, "resolves_on": "2027-01-20", "resolution_source": "EIA", "status": "open",
            "track": track, "horizon_days": days}

@pytest.mark.parametrize("track,days", [("swing", 2), ("swing", 10), ("position", 17), ("position", 120)])
def test_valid_horizons(track, days):
    assert V.is_valid(fc(track, days))

@pytest.mark.parametrize("track,days", [("swing", 1), ("swing", 11), ("position", 16), ("position", 121), ("position", 5), ("swing", 30)])
def test_invalid_horizons(track, days):
    assert not V.is_valid(fc(track, days))

def test_track_is_required():
    f = fc("swing", 5); del f["track"]
    assert not V.is_valid(f)
