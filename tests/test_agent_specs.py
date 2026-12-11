"""The agent specs carry the SPR rules the weekly run relies on."""
from run.weekly import load_agent


def flat(name):
    """The spec as one lower-case line, so a phrase may wrap across lines."""
    return " ".join(load_agent(name).instructions.split()).lower()


def test_the_mechanism_agent_has_the_spr_checklist():
    text = flat("mechanism-crude")
    for phrase in (
        "spr_pace_<event_id>",
        "spr_scheduled_week_ending_<date>",
        "spr_combined_pace_<date>",
        "barrels per day",
        "moves existing barrels",
        "disruption size",
        "imports or exports",
        "crude and products",
        "buffer",
        "even pace",
        "delayed or lost",
        "refinery runs and imports",
        "spr_shortfall_change_<date>",
        "lasting delay",
        "weeks_widening",
        "not proof",
        "required_pace_kbd",
        "withdrawal capacity",
        "later period",
        "stocks alone cannot",
        "spr_allocation_scenarios_<date>",
        "not contract priority",
        "scenarios, not facts",
        "unresolved",
        "not cancellation",
        "prompt market",
        "spr_delivery_months_<date>",
        "partial anticipation",
        "fully priced in",
        "no single",
        "change in expected",
    ):
        assert phrase in text, phrase


def test_the_challenger_names_spr_rivals():
    text = flat("challenger")
    for phrase in ("triggered the release", "exported", "refinery outages", "already expected",
                   "backwardation alone"):
        assert phrase in text, phrase


def test_the_expectations_agent_knows_what_each_spr_release_type_prices_in():
    text = flat("expectations")
    for phrase in (
        "mandated sale",
        "emergency drawdown",
        "exchange",
        "returns",
        "information, physical-flow and inventory effects",
        "compared with what was expected",
    ):
        assert phrase in text, phrase


def test_the_mechanism_agent_separates_who_holds_the_barrels_from_the_total():
    text = flat("mechanism-crude")
    assert "changes who holds" in text
    assert "earliest_return_month" in text


def test_the_mechanism_agent_keeps_grade_and_location_apart_from_cushing():
    # Ask Ray, 2026-12-10: a sour Gulf Coast barrel reaches Cushing only by displacement.
    text = flat("mechanism-crude")
    for phrase in (
        "grades and sites",
        "regional_crude_week_ending_<date>",
        "not by itself evidence",
        "does not prove there was no effect",
        "m2-m3",
        "sour differentials",
        "pipeline flows",
    ):
        assert phrase in text, phrase


def test_the_challenger_names_the_rivals_to_a_cushing_link():
    text = flat("challenger")
    for phrase in ("replacing foreign sour imports", "higher gulf coast refinery runs", "m2-m3"):
        assert phrase in text, phrase


def test_the_mechanism_agent_ranks_where_the_barrels_were_offset():
    # Ask Ray, 2026-12-10 (ray_58e724979e): imports, runs and Cushing rank the
    # routes but do not prove one; conflicting signals are mixed, not forced.
    text = flat("mechanism-crude")
    for phrase in (
        "over several weeks",
        "import replacement",
        "refinery absorption",
        "do not by themselves weaken m1-m2",
        "padd 3 stocks alone",
        "mixed or unresolved",
        "regional_seasonal_week_ending",
        "seasonally unusual",
        "not a fundamental surprise",
        "no curve",
        "before stocks do",
        "four-week",
        "regional_seasonal_backtest",
        "out of sample",
        "regional_surprise_week_ending",
        "never add up weeks yourself",
        "not against analyst expectations",
        "regional_disruption_check",
        "disruptions removed",
        "large_gaps",
        "regional_disruption_sensitivity",
        "depends on how disruptions are defined",
        "never pick the scenario",
        "stock level",
    ):
        assert phrase in text, phrase


def test_the_challenger_names_look_alikes_for_a_cushing_link():
    text = flat("challenger")
    for phrase in ("restarts after maintenance", "port closures", "pipeline outages", "contract expiry"):
        assert phrase in text, phrase


def test_the_mechanism_agent_follows_a_miss_past_contract_expiry():
    # Ask Ray, 2026-12-10 (ray_4570345c50): an expired month's miss does not roll
    # into the next front month; catch-up into today's M1 can weaken M1-M2;
    # catch-up may only refill stocks the miss drew down.
    text = flat("mechanism-crude")
    for phrase in (
        "does not roll into",
        "gulf coast sour differentials",
        "without a clear wti futures effect",
        "period losing availability",
        "can weaken m1-m2",
        "inherited",
        "past scarcity",
    ):
        assert phrase in text, phrase


def test_the_challenger_checks_the_direction_after_expiry():
    text = flat("challenger")
    for phrase in ("catch-up into the front month", "refills stocks"):
        assert phrase in text, phrase


def test_the_mechanism_agent_reads_the_year_end_draw_against_its_season():
    # E2c, Ask Ray ray_d18c792ec3: the late-November to December 31 Gulf Coast
    # draw is tax-driven and expected; read the deviation, not the headline.
    text = flat("mechanism-crude")
    for phrase in (
        "regional_year_end",
        "tax",
        "deviation from the median",
        "not the headline draw",
        "ownership",
        "january rebuild",
        "never sum weeks yourself",
    ):
        assert phrase in text, phrase
