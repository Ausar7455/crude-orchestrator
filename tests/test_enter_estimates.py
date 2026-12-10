"""Tests for `python -m run.enter_estimates`, the weekly typing helper. Written before the code."""
from datetime import datetime, timezone

import pytest

from run.enter_estimates import ALREADY_DONE, default_week, main, parse_mbbl
from steward.weekly_estimates import load_weekly_estimates

# Tuesday 15 December 2026, 5:05 pm US Eastern.
TUESDAY = datetime(2026, 12, 15, 22, 5, tzinfo=timezone.utc)


class Answers:
    def __init__(self, *answers):
        self.answers = list(answers)
        self.questions = []

    def __call__(self, question):
        self.questions.append(question)
        return self.answers.pop(0)


def start(tmp_path, *answers, argv=None, now=TUESDAY, text="estimates:\n"):
    path = tmp_path / "weekly_estimates.yaml"
    if text is not None:
        path.write_text(text, encoding="utf-8")
    said, opened = [], []
    ask = Answers(*answers)
    code = main(argv or [], path=path, ask=ask, say=said.append, now=now, open_page=opened.append)
    return code, path, ask, said, opened


@pytest.mark.parametrize("now, week", [
    (TUESDAY, "2026-12-11"),
    (datetime(2026, 12, 16, 14, 0, tzinfo=timezone.utc), "2026-12-11"),  # Wednesday
    (datetime(2026, 12, 11, 20, 0, tzinfo=timezone.utc), "2026-12-04"),  # that Friday itself
    # Saturday 00:30 UTC is still Friday evening in New York.
    (datetime(2026, 12, 12, 0, 30, tzinfo=timezone.utc), "2026-12-04"),
])
def test_the_default_week_is_the_last_friday_already_over(now, week):
    assert default_week(now).isoformat() == week


@pytest.mark.parametrize("typed, value", [
    ("-2.1", -2.1), ("-2.100M", -2.1), ("+1.5M", 1.5), (" 0.8 m ", 0.8), ("", None),
])
def test_numbers_are_read_as_the_calendars_print_them(typed, value):
    assert parse_mbbl(typed) == value


def test_a_typical_tuesday_saves_both_figures(tmp_path):
    code, path, _, said, opened = start(tmp_path, "", "-2.100M", "-1.5")
    assert code == 0
    assert len(opened) == 2 and all(url.startswith("https://") for url in opened)
    result = load_weekly_estimates(path, retrieved_at=TUESDAY)
    assert result.rejected == []
    assert [(r["record_id"], r["value"], r["published_at"]) for r in result.records] == [
        ("ev_API_WSR_CRUDE_20261211", -2100, "2026-12-15T22:05:00Z"),
        ("ev_CONSENSUS_EIA_CRUDE_20261211", -1500, "2026-12-15T22:05:00Z"),
    ]
    assert any("Saved 2" in line for line in said)


def test_comments_in_the_file_are_kept(tmp_path):
    _, path, *_ = start(tmp_path, "", "-2.1", "", text="# notes\nestimates:\n")
    assert path.read_text(encoding="utf-8").startswith("# notes\nestimates:\n")


def test_a_blank_answer_skips_that_figure(tmp_path):
    code, path, *_ = start(tmp_path, "", "", "-1.5")
    assert code == 0
    [record] = load_weekly_estimates(path, retrieved_at=TUESDAY).records
    assert record["series_id"] == "CONSENSUS.PET.WCESTUS1.W.CHANGE"


def test_a_typo_is_asked_again(tmp_path):
    code, path, ask, said, _ = start(tmp_path, "", "two", "-2.1", "")
    assert code == 0
    assert len(ask.questions) == 4
    assert any("not a number" in line for line in said)


def test_another_week_can_be_typed(tmp_path):
    _, path, *_ = start(tmp_path, "2026-12-04", "1.2", "")
    [record] = load_weekly_estimates(path, retrieved_at=TUESDAY).records
    assert record["record_id"] == "ev_API_WSR_CRUDE_20261204"


def test_a_figure_already_typed_is_not_asked_again(tmp_path):
    start(tmp_path, "", "-2.1", "")
    code, path, ask, said, _ = start(tmp_path, "", "-1.5", text=None)
    assert code == 0
    assert len(ask.questions) == 2  # the week, then only the consensus
    assert len(load_weekly_estimates(path, retrieved_at=TUESDAY).records) == 2


def test_only_if_missing_stays_quiet_when_the_week_is_done(tmp_path):
    start(tmp_path, "", "-2.1", "-1.5")
    code, _, ask, said, opened = start(tmp_path, argv=["--only-if-missing"], text=None)
    assert code == ALREADY_DONE
    assert ask.questions == [] and opened == [] and said == []


def test_no_browser_opens_nothing(tmp_path):
    _, _, _, _, opened = start(tmp_path, "", "", "", argv=["--no-browser"])
    assert opened == []


def test_a_missing_file_is_created(tmp_path):
    code, path, *_ = start(tmp_path, "", "-2.1", "", text=None)
    assert code == 0
    assert len(load_weekly_estimates(path, retrieved_at=TUESDAY).records) == 1
