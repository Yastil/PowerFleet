"""Load the three CSVs into an in-memory SQLite database and describe it."""
from __future__ import annotations

import csv
import re
import sqlite3
import threading
from pathlib import Path

REGISTRY_CSV = "asset_registry.csv"
METRICS_CSV = "daily_asset_metrics.csv"
ALERTS_CSV = "alert_events.csv"

_SCHEMA = """
CREATE TABLE asset_registry (
    asset_id TEXT PRIMARY KEY,
    asset_name TEXT NOT NULL,
    region TEXT NOT NULL,
    device_model TEXT NOT NULL,
    asset_type TEXT NOT NULL,
    refrigerated INTEGER NOT NULL
);
CREATE TABLE daily_asset_metrics (
    date TEXT NOT NULL,
    asset_id TEXT NOT NULL,
    idle_minutes REAL,
    trip_count INTEGER,
    engine_hours REAL,
    battery_min_voltage REAL,
    refrigeration_avg_temp_c REAL,
    odometer_km REAL,
    PRIMARY KEY (date, asset_id)
);
CREATE TABLE alert_events (
    timestamp TEXT NOT NULL,
    event_date TEXT NOT NULL,
    asset_id TEXT NOT NULL,
    alert_type TEXT NOT NULL,
    severity TEXT,
    sensor_value TEXT,
    reading REAL,
    note TEXT,
    source_asset_id TEXT NOT NULL,
    source_row_count INTEGER NOT NULL
);
"""

# What one row of each table represents, and the unit of each measure used in answers.
ROW_MEANING = {
    "asset_registry": "one asset (vehicle or trailer) and its fixed attributes",
    "daily_asset_metrics": "one asset on one calendar day: daily summary metrics",
    "alert_events": "one distinct alert event raised for one asset at one UTC timestamp",
}
UNITS = {
    "idle_minutes": "minutes per day",
    "trip_count": "trips per day",
    "engine_hours": "hours per day",
    "battery_min_voltage": "volts (lowest reading that day)",
    "refrigeration_avg_temp_c": "°C (average over the day; blank for non-refrigerated assets)",
    "odometer_km": "km",
    "alert_events.reading": (
        "numeric form of sensor_value: volts for battery_low, °C for temperature_high, "
        "NULL for error_code (sensor_value then holds the code, e.g. E104)"
    ),
}


class Database:
    """A read-only handle over the loaded data. Tool handlers are its only callers."""

    def __init__(self, connection: sqlite3.Connection, load_report: dict):
        self._connection = connection
        self._lock = threading.Lock()
        self.load_report = load_report
        self.regions = [r["region"] for r in self.query("SELECT DISTINCT region FROM asset_registry ORDER BY region")]
        self.asset_ids = [r["asset_id"] for r in self.query("SELECT asset_id FROM asset_registry ORDER BY asset_id")]
        self.coverage = {
            "daily_asset_metrics": self._span("SELECT MIN(date) AS lo, MAX(date) AS hi FROM daily_asset_metrics"),
            "alert_events": self._span("SELECT MIN(event_date) AS lo, MAX(event_date) AS hi FROM alert_events"),
        }
        self.metadata = _describe(self)

    def query(self, sql: str, params: tuple | dict = ()) -> list[dict]:
        with self._lock:
            cursor = self._connection.execute(sql, params)
            return [dict(row) for row in cursor.fetchall()]

    def _span(self, sql: str) -> tuple[str, str] | None:
        row = self.query(sql)[0]
        return (row["lo"], row["hi"]) if row["lo"] else None

    def canonical_asset_id(self, raw: str) -> str | None:
        """Map an asset ID in any observed form (e.g. "a-108") to its registry ID."""
        return _canonical(raw, set(self.asset_ids))


def _canonical(raw: str, registry_ids: set[str]) -> str | None:
    if raw in registry_ids:
        return raw
    squeezed = re.sub(r"[^A-Za-z0-9]", "", raw).upper()
    return squeezed if squeezed in registry_ids else None


def _number(value: str) -> float | None:
    """Blank numeric fields are missing values, never zero."""
    value = (value or "").strip()
    if not value:
        return None
    try:
        return float(value)
    except ValueError:
        return None


def _read(path: Path) -> list[dict]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def load_database(data_dir: Path) -> Database:
    connection = sqlite3.connect(":memory:", check_same_thread=False)
    connection.row_factory = sqlite3.Row
    connection.executescript(_SCHEMA)

    registry = _read(data_dir / REGISTRY_CSV)
    connection.executemany(
        "INSERT INTO asset_registry VALUES (?, ?, ?, ?, ?, ?)",
        [
            (r["asset_id"].strip(), r["asset_name"], r["region"], r["device_model"], r["asset_type"],
             1 if r["refrigerated"].strip().lower() == "true" else 0)
            for r in registry
        ],
    )
    registry_ids = {r["asset_id"].strip() for r in registry}

    metrics = _read(data_dir / METRICS_CSV)
    connection.executemany(
        "INSERT INTO daily_asset_metrics VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (r["date"], r["asset_id"].strip(), _number(r["idle_minutes"]),
             None if _number(r["trip_count"]) is None else int(_number(r["trip_count"])),
             _number(r["engine_hours"]), _number(r["battery_min_voltage"]),
             _number(r["refrigeration_avg_temp_c"]), _number(r["odometer_km"]))
            for r in metrics
        ],
    )

    # Alerts: normalise legacy asset IDs against the registry, then collapse rows that are
    # identical in every field. Rows that differ in any field (e.g. two different readings)
    # stay separate events.
    alerts = _read(data_dir / ALERTS_CSV)
    normalised: dict[str, str] = {}
    unmatched: set[str] = set()
    events: dict[tuple, dict] = {}
    for row in alerts:
        raw_id = row["asset_id"].strip()
        asset_id = _canonical(raw_id, registry_ids)
        if asset_id is None:
            unmatched.add(raw_id)
            asset_id = raw_id
        elif asset_id != raw_id:
            normalised[raw_id] = asset_id
        key = (row["timestamp"], asset_id, row["alert_type"], row["severity"], row["sensor_value"], row["note"])
        if key in events:
            events[key]["source_row_count"] += 1
        else:
            events[key] = {"source_asset_id": raw_id, "source_row_count": 1}
    connection.executemany(
        "INSERT INTO alert_events VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (timestamp, timestamp[:10], asset_id, alert_type, severity, sensor_value,
             _number(sensor_value), note, extra["source_asset_id"], extra["source_row_count"])
            for (timestamp, asset_id, alert_type, severity, sensor_value, note), extra in events.items()
        ],
    )
    connection.commit()
    connection.execute("PRAGMA query_only = ON")  # nothing can write after loading

    report = {
        "alert_rows_read": len(alerts),
        "alert_events_kept": len(events),
        "duplicate_alert_rows_removed": len(alerts) - len(events),
        "asset_ids_normalised": normalised,
        "asset_ids_not_in_registry": sorted(unmatched),
    }
    return Database(connection, report)


def _describe(db: Database) -> str:
    """The compact metadata summary shared by the router and the answering model.

    It describes structure, units, coverage and caveats. It deliberately contains no
    asset-level readings: those have to come from an executed query.
    """
    lines = ["Tables (SQLite, loaded from the three CSV files):"]
    sources = {"asset_registry": REGISTRY_CSV, "daily_asset_metrics": METRICS_CSV, "alert_events": ALERTS_CSV}
    for table, source in sources.items():
        columns = ", ".join(r["name"] for r in db.query(f"PRAGMA table_info({table})"))
        count = db.query(f"SELECT COUNT(*) AS n FROM {table}")[0]["n"]
        lines.append(f"- {table} (from {source}, {count} rows). One row = {ROW_MEANING[table]}. Columns: {columns}.")
    lines.append("Joins: daily_asset_metrics.asset_id = asset_registry.asset_id; alert_events.asset_id = asset_registry.asset_id.")
    lines.append("Units: " + "; ".join(f"{name} = {unit}" for name, unit in UNITS.items()) + ".")

    metrics, alerts = db.coverage["daily_asset_metrics"], db.coverage["alert_events"]
    lines.append("Date coverage (each table separately; timestamps and dates are UTC):")
    lines.append(f"- daily_asset_metrics: {metrics[0]} to {metrics[1]} inclusive." if metrics else "- daily_asset_metrics: empty.")
    lines.append(f"- alert_events: {alerts[0]} to {alerts[1]} inclusive." if alerts else "- alert_events: empty.")
    lines.append("- asset_registry: undated.")
    if metrics and alerts and metrics != alerts:
        lines.append("  The two coverages differ, so an alert on a date does not mean daily metrics exist for that date.")

    lines.append(f"Registry values: regions = {', '.join(db.regions)}; "
                 f"{len(db.asset_ids)} asset IDs from {db.asset_ids[0]} to {db.asset_ids[-1]}; "
                 "refrigerated is 1 for refrigerated assets.")
    alert_types = ", ".join(r["alert_type"] for r in db.query("SELECT DISTINCT alert_type FROM alert_events ORDER BY 1"))
    lines.append(f"Alert types present: {alert_types}.")

    report = db.load_report
    lines.append("Caveats:")
    lines.append("- daily_asset_metrics holds daily summaries only: refrigeration_avg_temp_c is a daily average and "
                 "battery_min_voltage a daily minimum, so the duration of any excursion cannot be derived from them.")
    lines.append("- Blank numeric fields are loaded as NULL (missing), never as zero. A trip_count of 0 is a recorded zero.")
    if report["asset_ids_normalised"]:
        forms = ", ".join(f"{raw} -> {clean}" for raw, clean in report["asset_ids_normalised"].items())
        lines.append(f"- Legacy asset ID forms in alert_events were normalised against the registry ({forms}); "
                     "the original form is kept in source_asset_id.")
    if report["asset_ids_not_in_registry"]:
        lines.append(f"- Alert asset IDs with no registry match: {', '.join(report['asset_ids_not_in_registry'])}.")
    lines.append(f"- Exact duplicate alert rows were collapsed after normalisation: {report['alert_rows_read']} rows read, "
                 f"{report['alert_events_kept']} distinct events kept (source_row_count records how many rows each event came from). "
                 "Events that differ in any field, such as a different reading or timestamp, are kept as separate events.")
    return "\n".join(lines)
