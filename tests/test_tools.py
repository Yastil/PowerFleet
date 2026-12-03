"""The six local operations: correct rows, explicit gaps, and strict argument validation."""
import json

import pytest

from aura.tools import can_render_directly, render_rows


def run(aura, name, **arguments):
    return aura.toolbox.execute(name, json.dumps(arguments))


def test_top_idle_example_from_the_brief(aura):
    result = run(aura, "top_idle_assets", date="2026-03-11", limit=5, region="North")
    assert [(r["asset_id"], r["idle_minutes"]) for r in result["rows"]] == [
        ("A110", 268), ("A102", 241), ("A101", 210), ("A103", 84), ("A108", 42)]
    assert result["filters"] == {"date": "2026-03-11", "limit": 5, "region": "North"}
    assert result["sources"] == ["daily_asset_metrics.csv", "asset_registry.csv"] and result["gaps"] == []


def test_top_idle_all_regions(aura):
    result = run(aura, "top_idle_assets", date="2026-03-11", limit=5, region=None)
    assert [r["asset_id"] for r in result["rows"]] == ["A110", "A102", "A105", "A107", "A101"]


def test_date_outside_metrics_coverage_is_a_gap_not_a_zero(aura):
    result = run(aura, "top_idle_assets", date="2026-03-12", limit=5, region=None)
    assert result["rows"] == [] and "outside daily_asset_metrics coverage (2026-03-10 to 2026-03-11)" in result["gaps"][0]
    zero = run(aura, "zero_trip_assets", date="2026-03-12", region="North")
    assert zero["rows"] == [] and "different from zero trips" in zero["gaps"][0]


def test_zero_trips_recorded_zero_versus_true_empty_result(aura):
    north = run(aura, "zero_trip_assets", date="2026-03-11", region="North")
    assert [(r["asset_id"], r["engine_hours"]) for r in north["rows"]] == [("A101", 5.1), ("A102", 2.7), ("A110", 3.2)]
    west = run(aura, "zero_trip_assets", date="2026-03-11", region="West")
    assert west["rows"] == [] and west["gaps"] == []
    assert west["scope"] == {"assets_in_registry": 2, "assets_with_trip_count_recorded": 2}


def test_direct_rendering_keeps_the_three_cases_apart(aura):
    recorded_zero = render_rows([run(aura, "zero_trip_assets", date="2026-03-11", region="North")])[0]
    empty = render_rows([run(aura, "zero_trip_assets", date="2026-03-11", region="West")])[0]
    outside = render_rows([run(aura, "zero_trip_assets", date="2026-03-12", region="West")])[0]
    assert "A101" in recorded_zero and "5 of 5 registered assets" in recorded_zero
    assert "No asset in the West region has a recorded trip count of 0" in empty and "2 of 2" in empty
    assert "cannot be determined" in outside and "outside daily_asset_metrics coverage" in outside
    ranking = run(aura, "top_idle_assets", date="2026-03-11", limit=3, region=None)
    assert can_render_directly([ranking], "Which 3 assets had the highest idle time on 2026-03-11?")
    assert not can_render_directly([ranking, ranking], "Top 3 idle assets on two dates")          # several operations
    assert not can_render_directly([ranking], "Why is idle time so high on 2026-03-11?")          # asks for a reason
    assert not can_render_directly([ranking], "How many assets idled on 2026-03-11?")             # asks for a count
    assert not can_render_directly([ranking], "A110 idle time", aura.toolbox.names_asset("What was A-110's idle time?"))
    assert not aura.toolbox.names_asset("E104 on a PX-200 on 2026-03-11")
    assert can_render_directly([run(aura, "top_idle_assets", date="2026-03-11", limit=3, region=None)])
    assert not can_render_directly([run(aura, "top_idle_assets", date="bad", limit=3, region=None)])
    assert not can_render_directly([run(aura, "asset_battery_alerts", asset_id="A104", start_date="2026-03-10", end_date="2026-03-12")])


def test_battery_history_and_missing_daily_metrics(aura):
    result = run(aura, "asset_battery_alerts", asset_id="A104", start_date="2026-03-10", end_date="2026-03-12")
    assert [(r["timestamp"], r["reading_volts"]) for r in result["rows"]] == [
        ("2026-03-10T02:14:00Z", 11.6), ("2026-03-11T02:09:00Z", 11.5), ("2026-03-12T02:21:00Z", 11.4)]
    assert [(d["date"], d["battery_min_voltage"]) for d in result["daily_minimum_voltage"]] == [("2026-03-10", 11.6), ("2026-03-11", 11.5)]
    assert any("2026-03-12" in gap and "unknown" in gap for gap in result["gaps"])
    one_day = run(aura, "asset_battery_alerts", asset_id="A104", start_date="2026-03-11", end_date="2026-03-11")
    assert one_day["row_count"] == 1


def test_refrigerated_temperature_counts_distinct_alerts(aura):
    result = run(aura, "refrigerated_temperature", region="North", date="2026-03-11", asset_id=None)
    by_asset = {r["asset_id"]: r for r in result["rows"]}
    assert set(by_asset) == {"A103", "A108"}
    assert by_asset["A103"]["daily_avg_temp_c"] == 6.8 and by_asset["A103"]["alerts"] == []
    assert by_asset["A108"]["daily_avg_temp_c"] == 9.4
    assert [a["reading_c"] for a in by_asset["A108"]["alerts"]] == [10.2, 9.8] and result["distinct_alert_count"] == 2
    assert any("cannot show how long" in gap for gap in result["gaps"])
    legacy_form = run(aura, "refrigerated_temperature", region=None, date="2026-03-11", asset_id="A-108")
    assert legacy_form["filters"]["asset_id"] == "A108" and legacy_form["distinct_alert_count"] == 2
    not_reefer = run(aura, "refrigerated_temperature", region=None, date="2026-03-11", asset_id="A104")
    assert not_reefer["rows"] == [] and "not a refrigerated asset" in not_reefer["gaps"][0]


def test_maintenance_follow_up_finds_recurring_alerts_with_metrics(aura):
    result = run(aura, "maintenance_follow_up", start_date="2026-03-10", end_date="2026-03-12", region=None)
    recurring = {r["asset_id"]: r for r in result["rows"]}
    assert set(recurring) == {"A101", "A102", "A104", "A108", "A110"}
    assert recurring["A102"]["recurring_alerts"][0] == {
        "alert": "error_code E104", "event_count": 3, "distinct_days": 2,
        "timestamps": "2026-03-10T08:12:00Z | 2026-03-10T08:18:00Z | 2026-03-11T08:16:00Z"}
    assert recurring["A104"]["recurring_alerts"][0]["readings"] == "11.6 | 11.5 | 11.4"
    assert recurring["A101"]["zero_trip_days_with_engine_hours"] == ["2026-03-11"]
    assert {a["asset_id"] for a in result["non_recurring_alerts"]} == {"A103", "A105"}
    north = run(aura, "maintenance_follow_up", start_date="2026-03-10", end_date="2026-03-12", region="North")
    assert {r["asset_id"] for r in north["rows"]} == {"A101", "A102", "A108", "A110"}


@pytest.mark.parametrize("name, arguments, fragment", [
    ("top_idle_assets", {"date": "11/03/2026", "limit": 5, "region": None}, "ISO date"),
    ("top_idle_assets", {"date": "2026-02-30", "limit": 5, "region": None}, "not a real calendar date"),
    ("top_idle_assets", {"date": "2026-03-11", "limit": 0, "region": None}, "whole number from 1"),
    ("top_idle_assets", {"date": "2026-03-11", "limit": "5", "region": None}, "whole number from 1"),
    ("zero_trip_assets", {"date": "2026-03-11", "region": "North' OR '1'='1"}, "Unknown region"),
    ("asset_battery_alerts", {"asset_id": "A999", "start_date": "2026-03-10", "end_date": "2026-03-12"}, "not in the asset registry"),
    ("asset_battery_alerts", {"asset_id": "A104", "start_date": "2026-03-12", "end_date": "2026-03-10"}, "must not be after"),
    ("drop_table", {}, "Unknown operation"),
])
def test_invalid_arguments_are_rejected_before_any_query(aura, name, arguments, fragment):
    result = run(aura, name, **arguments)
    assert fragment in result["error"] and "rows" not in result


def test_tool_schemas_are_strict_with_nullable_optionals(aura):
    specs = {spec["name"]: spec for spec in aura.toolbox.specs}
    assert set(specs) == {"search_docs", "top_idle_assets", "asset_battery_alerts", "refrigerated_temperature",
                          "zero_trip_assets", "maintenance_follow_up"}
    for spec in specs.values():
        parameters = spec["parameters"]
        assert spec["strict"] is True and parameters["additionalProperties"] is False
        assert parameters["required"] == list(parameters["properties"])
    region = specs["top_idle_assets"]["parameters"]["properties"]["region"]
    assert region["type"] == ["string", "null"] and region["enum"] == ["East", "North", "South", "West", None]
    assert list(specs["top_idle_assets"]["parameters"]["properties"]) == ["date", "limit", "region"]
    assert specs["refrigerated_temperature"]["parameters"]["properties"]["asset_id"]["type"] == ["string", "null"]


def test_region_filter_follows_the_users_words(aura):
    arguments = json.dumps({"date": "2026-03-11", "limit": 5, "region": "North"})
    named = aura.toolbox.execute("top_idle_assets", arguments, user_text="Top 5 idle assets in the north on 2026-03-11")
    assert named["filters"]["region"] == "North" and "region_ignored" not in named["filters"]
    unnamed = aura.toolbox.execute("top_idle_assets", arguments, user_text="Which 5 assets had the highest idle time on 2026-03-11?")
    assert unnamed["filters"]["region"] is None and unnamed["filters"]["region_ignored"] == "North"
    assert [row["asset_id"] for row in unnamed["rows"]] == ["A110", "A102", "A105", "A107", "A101"]
    assert "not applied" in unnamed["gaps"][0]


def test_a_named_asset_is_not_excluded_by_a_region(aura):
    """Seen live: the model asked for A108 (a North asset) with region East and got no rows."""
    result = run(aura, "refrigerated_temperature", region="East", date="2026-03-11", asset_id="A-108")
    assert result["filters"]["region"] is None and result["distinct_alert_count"] == 2
    assert [alert["reading_c"] for alert in result["rows"][0]["alerts"]] == [10.2, 9.8]


def test_related_sections_cover_codes_and_alert_types_found_in_results(aura):
    result = run(aura, "maintenance_follow_up", start_date="2026-03-10", end_date="2026-03-12", region=None)
    found = aura.toolbox.related_sections([result], seen=set())
    headings = {(s["source"], s["heading"]) for s in found}
    assert ("error_codes_current.md", "Codes") in headings and ("battery_alerts.md", "Low Battery Threshold") in headings
    assert all(s["status"] == "current" for s in found) and len(found) <= 4
    again = aura.toolbox.related_sections([result], seen=headings)
    assert not headings & {(s["source"], s["heading"]) for s in again}          # never repeats what was supplied
