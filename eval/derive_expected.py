"""Derive the facts behind the expected answers straight from the CSV files.

Deliberately independent of the application: it uses only the csv module, not aura/ or
SQLite, so the expectations are not produced by the code they are used to judge.

    python -m eval.derive_expected
"""
import csv
from collections import Counter
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "input" / "data"


def read(name):
    with (DATA / name).open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


registry = {row["asset_id"]: row for row in read("asset_registry.csv")}
metrics = read("daily_asset_metrics.csv")
raw_alerts = read("alert_events.csv")


def region(asset_id):
    return registry[asset_id]["region"]


# Normalise the legacy ID form, then drop rows that are identical in every field.
alerts, seen = [], set()
for row in raw_alerts:
    if row["asset_id"] not in registry:
        row = {**row, "asset_id": row["asset_id"].replace("-", "")}
    key = tuple(row.values())
    if key not in seen:
        seen.add(key)
        alerts.append(row)

print(f"alert rows in file: {len(raw_alerts)}; distinct events after normalising IDs: {len(alerts)}")
print("metrics dates:", sorted({m["date"] for m in metrics}))
print("alert dates:  ", sorted({a["timestamp"][:10] for a in alerts}))

day = [m for m in metrics if m["date"] == "2026-03-11"]
print("\nQ4 top 5 idle on 2026-03-11:")
for m in sorted(day, key=lambda m: (-int(m["idle_minutes"]), m["asset_id"]))[:5]:
    print("  ", m["asset_id"], m["idle_minutes"], region(m["asset_id"]))

print("\nQ5 / E4 A104 battery alerts:")
for a in alerts:
    if a["asset_id"] == "A104" and a["alert_type"] == "battery_low":
        print("  ", a["timestamp"], a["sensor_value"])
print("   A104 daily minimum voltage:", [(m["date"], m["battery_min_voltage"]) for m in metrics if m["asset_id"] == "A104"])

print("\nQ6 / E5 / E7 North refrigerated assets on 2026-03-11:")
for asset_id, asset in registry.items():
    if asset["region"] == "North" and asset["refrigerated"] == "true":
        average = [(m["date"], m["refrigeration_avg_temp_c"]) for m in metrics if m["asset_id"] == asset_id]
        readings = [(a["timestamp"], a["sensor_value"]) for a in alerts
                    if a["asset_id"] == asset_id and a["alert_type"] == "temperature_high"]
        print("  ", asset_id, "daily averages:", average, "| temperature alerts:", readings)
print("   raw file rows for A108/A-108 on 2026-03-11:",
      sum(1 for a in raw_alerts if a["asset_id"].replace("-", "") == "A108" and a["timestamp"].startswith("2026-03-11")))

for name in ("North", "West"):
    rows = [(m["asset_id"], m["trip_count"], m["engine_hours"]) for m in day if region(m["asset_id"]) == name]
    print(f"\nQ9 / E8 {name} trip counts on 2026-03-11:", rows)
    print("   zero trips:", [r for r in rows if r[1] == "0"])

print("\nQ10 recurring alerts (same asset and alert, 2 or more distinct events):")
groups = Counter((a["asset_id"], a["alert_type"] if a["alert_type"] != "error_code" else a["sensor_value"]) for a in alerts)
for (asset_id, alert), count in sorted(groups.items()):
    trips = [(m["date"][5:], m["trip_count"], m["idle_minutes"]) for m in metrics if m["asset_id"] == asset_id]
    print("  ", asset_id, alert, count, "RECURRING" if count >= 2 else "single", "| (date, trips, idle):", trips)

print("\nE3 metrics rows on 2026-03-12:", sum(1 for m in metrics if m["date"] == "2026-03-12"),
      "| alerts on 2026-03-12:", sum(1 for a in alerts if a["timestamp"].startswith("2026-03-12")))
print("E9 A999 in registry:", "A999" in registry)
