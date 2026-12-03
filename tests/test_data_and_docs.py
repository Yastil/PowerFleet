"""Loading, cleaning and retrieval. No model calls."""
import sqlite3

import pytest

from aura import config
from aura.questions import load_questions


def test_alerts_are_normalised_then_deduplicated(aura):
    report = aura.db.load_report
    assert report["alert_rows_read"] == 15 and report["alert_events_kept"] == 14
    assert report["asset_ids_normalised"] == {"A-108": "A108"}
    events = aura.db.query("SELECT * FROM alert_events WHERE asset_id = 'A108' ORDER BY timestamp")
    # The duplicated row collapses to one event; the different 9.8 reading stays separate.
    assert [(e["reading"], e["source_row_count"]) for e in events] == [(10.2, 2), (9.8, 1)]
    assert aura.db.query("SELECT COUNT(*) AS n FROM alert_events WHERE asset_id = 'A-108'")[0]["n"] == 0


def test_blank_numeric_fields_are_missing_not_zero(aura):
    row = aura.db.query("SELECT refrigeration_avg_temp_c FROM daily_asset_metrics WHERE asset_id = 'A101' AND date = '2026-03-11'")[0]
    assert row["refrigeration_avg_temp_c"] is None
    assert aura.db.query("SELECT COUNT(refrigeration_avg_temp_c) AS n FROM daily_asset_metrics")[0]["n"] == 8
    assert aura.db.query("SELECT reading FROM alert_events WHERE alert_type = 'error_code' LIMIT 1")[0]["reading"] is None


def test_database_is_read_only(aura):
    with pytest.raises(sqlite3.OperationalError):
        aura.db.query("DELETE FROM alert_events")


def test_metadata_reports_structure_and_coverage_but_no_readings(aura):
    metadata = aura.db.metadata
    assert "daily_asset_metrics: 2026-03-10 to 2026-03-11" in metadata
    assert "alert_events: 2026-03-10 to 2026-03-12" in metadata
    assert "daily_asset_metrics.asset_id = asset_registry.asset_id" in metadata
    assert "A-108 -> A108" in metadata and "15 rows read, 14 distinct events kept" in metadata
    for reading in ("268", "11.4", "10.2", "Truck-52"):  # asset-level values must come from a query
        assert reading not in metadata


def test_sections_keep_source_heading_and_status(aura):
    assert len(aura.docs.sections) == 22
    legacy = [s for s in aura.docs.sections if s.source == "legacy_error_codes_2023.md"]
    assert legacy and all(s.status == "superseded" and "Superseded in January 2025" in s.doc_note for s in legacy)
    current = next(s for s in aura.docs.sections if s.source == "error_codes_current.md")
    assert current.status == "current" and "Authority: Fleet Platform Support" in current.doc_note


def test_search_preserves_identifiers_and_flags_superseded(aura):
    hits = aura.docs.search("What does error code E104 mean?")
    assert 1 <= len(hits) <= config.MAX_EXCERPTS
    assert {(h["source"], h["status"]) for h in hits} >= {("error_codes_current.md", "current"), ("legacy_error_codes_2023.md", "superseded")}
    for query in ("PX-200 trips", "px200 trips"):
        assert aura.docs.search(query)[0]["source"] == "trip_detection_px200.md"
    order = aura.docs.search("If I see E104 and no trips on a PX-200 device, what should I check first?")
    assert "Recommended Troubleshooting Order" in [h["heading"] for h in order]


def test_search_returns_nothing_when_nothing_matches(aura):
    assert aura.docs.search("wifi password") == []
    assert aura.docs.search("") == []


def test_follow_up_search_skips_sections_already_supplied(aura):
    first = aura.docs.search("ignition anomalies")
    seen = {(h["source"], h["heading"]) for h in first}
    second = aura.docs.search("ignition anomalies", exclude=seen)
    assert second and not seen & {(h["source"], h["heading"]) for h in second}


def test_sample_questions_come_from_the_source_files_in_order():
    questions = load_questions()
    seed_lines = config.SEED_QUESTIONS.read_text(encoding="utf-8").splitlines()[1:]
    assert [q["question"] for q in questions[:10]] == [line.split(",", 2)[2] for line in seed_lines]
    assert questions[7]["question"] == "If I see E104 and no trips on a PX-200 device, what should I check first?"
    assert [q["id"] for q in questions[10:]] == [f"E{n}" for n in range(1, 11)]
    assert all(set(q) == {"id", "question", "set"} for q in questions)  # no categories, rationales or expectations
