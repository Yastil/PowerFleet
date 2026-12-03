"""The local operations the selected model can request.

The model never sees a database connection. It picks an operation and supplies typed
arguments; the handler here validates them and binds them to a fixed, read-only SQL
statement. Every result carries rows, units, the filters that were applied, source files
and any coverage gaps, so "recorded zero", "no matching records" and "outside coverage"
stay distinguishable.
"""
from __future__ import annotations

import json
import re
from datetime import date, timedelta

from .database import ALERTS_CSV, METRICS_CSV, REGISTRY_CSV, Database
from .docs_index import DocsIndex

MAX_LIMIT = 50
MAX_RANGE_DAYS = 92
MAX_RELATED = 4  # documentation sections added for codes and alert types found in results
LIST_TOOLS = {"top_idle_assets", "zero_trip_assets"}  # results a user can read as-is


class ToolInputError(ValueError):
    """Arguments that fail validation. Reported back to the model, never executed."""


class Toolbox:
    def __init__(self, db: Database, docs: DocsIndex):
        self.db = db
        self.docs = docs
        self.specs = _build_specs(db, docs)
        self._handlers = {
            "search_docs": self._search_docs,
            "top_idle_assets": self._top_idle_assets,
            "asset_battery_alerts": self._asset_battery_alerts,
            "refrigerated_temperature": self._refrigerated_temperature,
            "zero_trip_assets": self._zero_trip_assets,
            "maintenance_follow_up": self._maintenance_follow_up,
        }

    def execute(self, name: str, arguments: str | dict, seen_sections: set[tuple[str, str]] | None = None,
                user_text: str | None = None) -> dict:
        """Run one operation. Never raises: invalid input comes back as an error result.

        `user_text` is what the user typed this conversation (question and replies). When it is
        given, a region filter is applied only if the user named that region; see _unrequested_region.
        """
        try:
            handler = self._handlers.get(name)
            if handler is None:
                raise ToolInputError(f"Unknown operation '{name}'.")
            args = json.loads(arguments) if isinstance(arguments, str) else dict(arguments)
            if not isinstance(args, dict):
                raise ToolInputError("Arguments must be a JSON object.")
            if name == "search_docs":
                return handler(args, seen_sections or set())
            ignored = self._unrequested_region(args, user_text)
            if ignored:
                args["region"] = None
            result = handler(args)
            if ignored:
                result["filters"]["region_ignored"] = ignored
                result["gaps"].insert(0, f"A region filter of {ignored} was requested but not applied, because the user "
                                         "did not name that region. These results cover all regions.")
            return result
        except (ToolInputError, json.JSONDecodeError) as error:
            return {"tool": name, "error": str(error)}

    def names_asset(self, text: str) -> bool:
        """True when the text mentions an asset from the registry, in current or legacy form."""
        return any(self.db.canonical_asset_id(token) for token in re.findall(r"[A-Za-z]+-?\d+", text))

    def related_sections(self, results: list[dict], seen: set[tuple[str, str]]) -> list[dict]:
        """Documentation for the error codes and alert types that turned up in operation results.

        The model has one round of operations, so it cannot look up a code it only learns about
        from the rows. Aura does that search for it: current documents only, skipping sections
        already supplied. Seen live: "What is wrong with A102?" returned E104 events and the
        answer said the evidence did not explain what E104 means.
        """
        dump = json.dumps([r for r in results if "error" not in r and r.get("tool") != "search_docs"])
        codes = list(dict.fromkeys(re.findall(r"\bE\d{3}\b", dump)))
        types = [t for t in dict.fromkeys(re.findall(r"\b(battery_low|temperature_high)\b", dump))]
        queries = (["error codes " + " ".join(codes)] if codes else []) + [t.replace("_", " ") for t in types]
        found: list[dict] = []
        for query in queries:
            skip = seen | {(s["source"], s["heading"]) for s in found}
            found += [hit for hit in self.docs.search(query, exclude=skip) if hit["status"] == "current"][:2]
        return found[:MAX_RELATED]

    def _unrequested_region(self, args: dict, user_text: str | None) -> str | None:
        """Return the region the model supplied if the user never mentioned it.

        Seen live: an unrequested region ("North") silently narrowed a ranking. The cause then was
        the schema, now fixed, but the rule stays as a second line of defence: the user's words
        decide the filter, not the model.
        """
        value = args.get("region")
        if user_text is None or not isinstance(value, str):
            return None
        region = next((r for r in self.db.regions if r.lower() == value.strip().lower()), None)
        if region is None or region.lower() in user_text.lower():
            return None
        return region

    # --- argument validation -----------------------------------------------------------
    def _date(self, args: dict, key: str) -> str:
        value = args.get(key)
        if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            raise ToolInputError(f"'{key}' must be an ISO date in the form YYYY-MM-DD.")
        try:
            date.fromisoformat(value)
        except ValueError:
            raise ToolInputError(f"'{key}' is not a real calendar date: {value}.") from None
        return value

    def _range(self, args: dict) -> tuple[str, str]:
        start, end = self._date(args, "start_date"), self._date(args, "end_date")
        if start > end:
            raise ToolInputError("'start_date' must not be after 'end_date'. The range is inclusive.")
        if (date.fromisoformat(end) - date.fromisoformat(start)).days >= MAX_RANGE_DAYS:
            raise ToolInputError(f"The date range may span at most {MAX_RANGE_DAYS} days.")
        return start, end

    def _region(self, args: dict) -> str | None:
        value = args.get("region")
        if value is None:
            return None
        match = next((r for r in self.db.regions if isinstance(value, str) and r.lower() == value.strip().lower()), None)
        if match is None:
            raise ToolInputError(f"Unknown region '{value}'. Regions in the registry: {', '.join(self.db.regions)}.")
        return match

    def _asset(self, args: dict, required: bool) -> str | None:
        value = args.get("asset_id")
        if value is None:
            if required:
                raise ToolInputError("'asset_id' is required.")
            return None
        asset_id = self.db.canonical_asset_id(value) if isinstance(value, str) else None
        if asset_id is None:
            raise ToolInputError(
                f"Asset '{value}' is not in the asset registry. "
                f"Registered IDs run from {self.db.asset_ids[0]} to {self.db.asset_ids[-1]}."
            )
        return asset_id

    def _limit(self, args: dict) -> int:
        value = args.get("limit")
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= MAX_LIMIT:
            raise ToolInputError(f"'limit' must be a whole number from 1 to {MAX_LIMIT}.")
        return value

    # --- coverage helpers --------------------------------------------------------------
    def _coverage_text(self, table: str) -> str:
        span = self.db.coverage[table]
        return f"{span[0]} to {span[1]}" if span else "no rows"

    def _outside(self, table: str, day: str) -> bool:
        span = self.db.coverage[table]
        return span is None or not span[0] <= day <= span[1]

    def _days_outside(self, table: str, start: str, end: str) -> list[str]:
        days, current, last = [], date.fromisoformat(start), date.fromisoformat(end)
        while current <= last:
            if self._outside(table, current.isoformat()):
                days.append(current.isoformat())
            current += timedelta(days=1)
        return days

    def _range_gap(self, table: str, start: str, end: str) -> list[str]:
        outside = self._days_outside(table, start, end)
        if not outside:
            return []
        label = outside[0] if len(outside) == 1 else f"{outside[0]} to {outside[-1]}"
        scope = "The whole requested range" if len(outside) == (date.fromisoformat(end) - date.fromisoformat(start)).days + 1 else label
        return [f"{scope} is outside {table} coverage ({self._coverage_text(table)}): nothing is recorded there, which is not the same as zero."]

    # --- operations --------------------------------------------------------------------
    def _search_docs(self, args: dict, seen: set[tuple[str, str]]) -> dict:
        query = args.get("query")
        if not isinstance(query, str) or not query.strip():
            raise ToolInputError("'query' must be a non-empty string.")
        rows = self.docs.search(query, exclude=seen)
        gaps = [] if rows else ["No further documentation section matches this query."]
        return {
            "tool": "search_docs",
            "filters": {"query": query, "excluded": "sections already supplied this turn"},
            "rows": rows,
            "row_count": len(rows),
            "sources": sorted({r["source"] for r in rows}),
            "gaps": gaps,
        }

    def _top_idle_assets(self, args: dict) -> dict:
        day, limit, region = self._date(args, "date"), self._limit(args), self._region(args)
        params = {"date": day, "region": region, "limit": limit}
        rows = self.db.query(
            """
            SELECT m.asset_id, r.asset_name, r.region, m.idle_minutes
            FROM daily_asset_metrics AS m
            JOIN asset_registry AS r ON r.asset_id = m.asset_id
            WHERE m.date = :date
              AND (:region IS NULL OR r.region = :region)
              AND m.idle_minutes IS NOT NULL
            ORDER BY m.idle_minutes DESC, m.asset_id ASC
            LIMIT :limit
            """,
            params,
        )
        for rank, row in enumerate(rows, start=1):
            row["rank"] = rank
        gaps = []
        if self._outside("daily_asset_metrics", day):
            gaps.append(f"{day} is outside daily_asset_metrics coverage ({self._coverage_text('daily_asset_metrics')}): "
                        "no idle time is recorded for that date, so no ranking exists.")
        else:
            missing = self.db.query(
                """
                SELECT COUNT(*) AS n FROM daily_asset_metrics AS m
                JOIN asset_registry AS r ON r.asset_id = m.asset_id
                WHERE m.date = :date AND (:region IS NULL OR r.region = :region) AND m.idle_minutes IS NULL
                """,
                params,
            )[0]["n"]
            if missing:
                gaps.append(f"{missing} asset(s) have no idle_minutes value on {day} and are not ranked.")
            if len(rows) < limit:
                gaps.append(f"Only {len(rows)} asset(s) have idle time recorded for these filters, fewer than the {limit} requested.")
        return {
            "tool": "top_idle_assets",
            "filters": {"date": day, "limit": limit, "region": region},
            "units": {"idle_minutes": "minutes per day"},
            "order": "idle_minutes descending, then asset_id ascending",
            "rows": rows,
            "row_count": len(rows),
            "sources": [METRICS_CSV, REGISTRY_CSV],
            "gaps": gaps,
        }

    def _zero_trip_assets(self, args: dict) -> dict:
        day, region = self._date(args, "date"), self._region(args)
        params = {"date": day, "region": region}
        rows = self.db.query(
            """
            SELECT m.asset_id, r.asset_name, r.region, r.device_model, m.trip_count, m.engine_hours
            FROM daily_asset_metrics AS m
            JOIN asset_registry AS r ON r.asset_id = m.asset_id
            WHERE m.date = :date AND (:region IS NULL OR r.region = :region) AND m.trip_count = 0
            ORDER BY m.asset_id ASC
            """,
            params,
        )
        scope = self.db.query(
            """
            SELECT COUNT(*) AS in_registry, COUNT(m.trip_count) AS with_trip_count
            FROM asset_registry AS r
            LEFT JOIN daily_asset_metrics AS m ON m.asset_id = r.asset_id AND m.date = :date
            WHERE (:region IS NULL OR r.region = :region)
            """,
            params,
        )[0]
        gaps = []
        if self._outside("daily_asset_metrics", day):
            gaps.append(f"{day} is outside daily_asset_metrics coverage ({self._coverage_text('daily_asset_metrics')}): "
                        "trip counts are not recorded for that date, which is different from zero trips.")
        elif scope["with_trip_count"] < scope["in_registry"]:
            gaps.append(f"{scope['in_registry'] - scope['with_trip_count']} asset(s) in scope have no trip_count recorded on {day}; "
                        "they are unknown, not zero.")
        return {
            "tool": "zero_trip_assets",
            "filters": {"date": day, "region": region},
            "units": {"trip_count": "trips per day", "engine_hours": "hours per day"},
            "rows": rows,
            "row_count": len(rows),
            "scope": {"assets_in_registry": scope["in_registry"], "assets_with_trip_count_recorded": scope["with_trip_count"]},
            "sources": [METRICS_CSV, REGISTRY_CSV],
            "gaps": gaps,
        }

    def _asset_battery_alerts(self, args: dict) -> dict:
        asset_id = self._asset(args, required=True)
        start, end = self._range(args)
        params = {"asset_id": asset_id, "start": start, "end": end}
        events = self.db.query(
            """
            SELECT timestamp, alert_type, severity, reading AS reading_volts, sensor_value, note
            FROM alert_events
            WHERE asset_id = :asset_id AND event_date BETWEEN :start AND :end
              AND (alert_type = 'battery_low' OR (alert_type = 'error_code' AND sensor_value = 'E201'))
            ORDER BY timestamp ASC
            """,
            params,
        )
        daily = self.db.query(
            """
            SELECT date, battery_min_voltage, engine_hours, trip_count
            FROM daily_asset_metrics
            WHERE asset_id = :asset_id AND date BETWEEN :start AND :end
            ORDER BY date ASC
            """,
            params,
        )
        asset = self.db.query("SELECT asset_id, asset_name, region, device_model FROM asset_registry WHERE asset_id = ?", (asset_id,))[0]
        gaps = self._range_gap("alert_events", start, end)
        missing_days = self._days_outside("daily_asset_metrics", start, end)
        if missing_days:
            gaps.append(f"No daily_asset_metrics rows exist for {', '.join(missing_days)} "
                        f"(coverage {self._coverage_text('daily_asset_metrics')}), so the daily minimum voltage is unknown on those dates "
                        "even where an alert was raised.")
        return {
            "tool": "asset_battery_alerts",
            "filters": {"asset_id": asset_id, "start_date": start, "end_date": end, "range": "inclusive, UTC dates"},
            "units": {"reading_volts": "volts at alert time", "battery_min_voltage": "volts (daily minimum)", "engine_hours": "hours per day"},
            "asset": asset,
            "rows": events,
            "row_count": len(events),
            "daily_minimum_voltage": daily,
            "sources": [ALERTS_CSV, METRICS_CSV, REGISTRY_CSV],
            "gaps": gaps,
        }

    def _refrigerated_temperature(self, args: dict) -> dict:
        day, region, asset_id = self._date(args, "date"), self._region(args), self._asset(args, required=False)
        if asset_id:
            region = None  # one named asset is the whole scope; a region alongside it can only exclude it by mistake
        params = {"date": day, "region": region, "asset_id": asset_id}
        rows = self.db.query(
            """
            SELECT r.asset_id, r.asset_name, r.region, m.refrigeration_avg_temp_c AS daily_avg_temp_c
            FROM asset_registry AS r
            LEFT JOIN daily_asset_metrics AS m ON m.asset_id = r.asset_id AND m.date = :date
            WHERE r.refrigerated = 1
              AND (:region IS NULL OR r.region = :region)
              AND (:asset_id IS NULL OR r.asset_id = :asset_id)
            ORDER BY r.asset_id ASC
            """,
            params,
        )
        alerts = self.db.query(
            """
            SELECT e.asset_id, e.timestamp, e.alert_type, e.severity, e.reading AS reading_c, e.sensor_value,
                   e.note, e.source_row_count, e.source_asset_id
            FROM alert_events AS e
            JOIN asset_registry AS r ON r.asset_id = e.asset_id
            WHERE e.event_date = :date AND r.refrigerated = 1
              AND (e.alert_type = 'temperature_high' OR (e.alert_type = 'error_code' AND e.sensor_value = 'E315'))
              AND (:region IS NULL OR r.region = :region)
              AND (:asset_id IS NULL OR r.asset_id = :asset_id)
            ORDER BY e.timestamp ASC
            """,
            params,
        )
        for row in rows:
            row["alerts"] = [
                {k: v for k, v in alert.items() if k != "asset_id"} for alert in alerts if alert["asset_id"] == row["asset_id"]
            ]
        gaps = []
        if asset_id and not rows:
            gaps.append(f"{asset_id} is not a refrigerated asset in the registry, so it has no refrigeration data.")
        elif not rows:
            gaps.append("No refrigerated assets match these filters in the registry.")
        if self._outside("daily_asset_metrics", day):
            gaps.append(f"{day} is outside daily_asset_metrics coverage ({self._coverage_text('daily_asset_metrics')}): no daily average exists for that date.")
        elif any(row["daily_avg_temp_c"] is None for row in rows):
            gaps.append("Some refrigerated assets have no daily average recorded on this date (shown as null).")
        if self._outside("alert_events", day):
            gaps.append(f"{day} is outside alert_events coverage ({self._coverage_text('alert_events')}).")
        if any(alert["source_row_count"] > 1 for alert in alerts):
            gaps.append("An alert with source_row_count above 1 appeared as identical duplicate rows in the file and is counted once.")
        gaps.append("Daily averages and point-in-time alert readings cannot show how long a temperature stayed out of range.")
        return {
            "tool": "refrigerated_temperature",
            "filters": {"date": day, "region": region, "asset_id": asset_id, "scope": "refrigerated assets only"},
            "units": {"daily_avg_temp_c": "°C, average over the day", "reading_c": "°C at alert time"},
            "rows": rows,
            "row_count": len(rows),
            "distinct_alert_count": len(alerts),
            "sources": [METRICS_CSV, ALERTS_CSV, REGISTRY_CSV],
            "gaps": gaps,
        }

    def _maintenance_follow_up(self, args: dict) -> dict:
        start, end = self._range(args)
        region = self._region(args)
        params = {"start": start, "end": end, "region": region}
        groups = self.db.query(
            """
            SELECT e.asset_id, r.asset_name, r.region, r.device_model,
                   CASE WHEN e.alert_type = 'error_code' THEN 'error_code ' || e.sensor_value ELSE e.alert_type END AS alert,
                   COUNT(*) AS event_count, COUNT(DISTINCT e.event_date) AS distinct_days,
                   GROUP_CONCAT(e.timestamp, ' | ') AS timestamps,
                   GROUP_CONCAT(CASE WHEN e.reading IS NOT NULL THEN e.reading END, ' | ') AS readings
            FROM (SELECT * FROM alert_events ORDER BY timestamp ASC) AS e
            JOIN asset_registry AS r ON r.asset_id = e.asset_id
            WHERE e.event_date BETWEEN :start AND :end AND (:region IS NULL OR r.region = :region)
            GROUP BY e.asset_id, alert
            ORDER BY event_count DESC, e.asset_id ASC
            """,
            params,
        )
        daily = self.db.query(
            """
            SELECT m.asset_id, m.date, m.trip_count, m.idle_minutes, m.engine_hours,
                   m.battery_min_voltage, m.refrigeration_avg_temp_c
            FROM daily_asset_metrics AS m
            JOIN asset_registry AS r ON r.asset_id = m.asset_id
            WHERE m.date BETWEEN :start AND :end AND (:region IS NULL OR r.region = :region)
            ORDER BY m.asset_id ASC, m.date ASC
            """,
            params,
        )
        rows = []
        for group in groups:
            if group["event_count"] < 2:
                continue
            row = next((r for r in rows if r["asset_id"] == group["asset_id"]), None)
            if row is None:
                metrics = [{k: v for k, v in d.items() if k != "asset_id" and v is not None} for d in daily if d["asset_id"] == group["asset_id"]]
                row = {
                    "asset_id": group["asset_id"], "asset_name": group["asset_name"], "region": group["region"],
                    "device_model": group["device_model"], "recurring_alerts": [], "daily_metrics": metrics,
                    "zero_trip_days_with_engine_hours": [
                        d["date"] for d in daily
                        if d["asset_id"] == group["asset_id"] and d["trip_count"] == 0 and (d["engine_hours"] or 0) > 0
                    ],
                }
                rows.append(row)
            row["recurring_alerts"].append({k: group[k] for k in ("alert", "event_count", "distinct_days", "timestamps", "readings") if group[k] is not None})
        single = [
            {"asset_id": g["asset_id"], "alert": g["alert"], "timestamp": g["timestamps"], **({"reading": g["readings"]} if g["readings"] else {})}
            for g in groups if g["event_count"] == 1
        ]
        gaps = self._range_gap("alert_events", start, end)
        missing_days = self._days_outside("daily_asset_metrics", start, end)
        if missing_days:
            gaps.append(f"No daily_asset_metrics rows exist for {', '.join(missing_days)} (coverage {self._coverage_text('daily_asset_metrics')}); "
                        "alerts on those dates have no corroborating daily metrics.")
        gaps.append("These are recorded co-occurrences over a short window. They can justify a follow-up check but do not establish a cause or a fault.")
        return {
            "tool": "maintenance_follow_up",
            "filters": {"start_date": start, "end_date": end, "region": region, "range": "inclusive, UTC dates",
                        "recurring": "2 or more distinct events of the same alert for one asset"},
            "units": {"idle_minutes": "minutes per day", "engine_hours": "hours per day", "battery_min_voltage": "volts (daily minimum)",
                      "refrigeration_avg_temp_c": "°C (daily average)", "readings": "volts for battery_low, °C for temperature_high"},
            "rows": rows,
            "row_count": len(rows),
            "non_recurring_alerts": single,
            "sources": [ALERTS_CSV, METRICS_CSV, REGISTRY_CSV],
            "gaps": gaps,
        }


# --- tool schemas (strict) -------------------------------------------------------------
def _function(name: str, description: str, properties: dict) -> dict:
    return {
        "type": "function",
        "name": name,
        "description": description,
        "strict": True,
        "parameters": {
            "type": "object",
            "properties": properties,
            "required": list(properties),  # strict mode: optional arguments are nullable instead
            "additionalProperties": False,
        },
    }


def _build_specs(db: Database, docs: DocsIndex) -> list[dict]:
    iso = "ISO date YYYY-MM-DD (UTC)."
    day = {"type": "string", "description": f"Required. {iso}"}
    region = {
        "type": ["string", "null"],
        # null has to be listed among the enum values. Without it the API's constrained output cannot
        # produce null at all, and every model was forced to pick a region (seen in the live run).
        "enum": [*db.regions, None],
        "description": "Optional filter. Use null (all regions) unless the user's own words name a region. "
                       "Do not infer a region from an asset and do not pick one by default.",
    }
    start = {"type": "string", "description": f"Required. First day of the range, inclusive. {iso}"}
    end = {"type": "string", "description": f"Required. Last day of the range, inclusive. {iso}"}
    return [
        _function(
            "search_docs",
            "Run one more targeted keyword (BM25) search over the support documentation when the excerpts already "
            "supplied miss a relevant topic. Returns up to four sections that were not already supplied. "
            "Documents and their section headings:\n" + docs.outline(),
            {"query": {"type": "string", "description": "Required. Keywords for the missing topic, e.g. an error code, device model or heading."}},
        ),
        _function(
            "top_idle_assets",
            "Rank assets by idle_minutes on one day, highest first (ties by asset_id). Source: daily_asset_metrics joined to asset_registry.",
            {
                "date": day,
                "limit": {"type": "integer", "description": f"Required. How many assets to return, 1 to {MAX_LIMIT}."},
                "region": region,
            },
        ),
        _function(
            "asset_battery_alerts",
            "Battery event history for one asset over an inclusive date range: each battery_low alert (and any E201 error code) "
            "with its timestamp and voltage reading, plus the daily minimum voltage on each day that has daily metrics.",
            {
                "asset_id": {"type": "string", "description": "Required. An asset ID from the registry, e.g. A104."},
                "start_date": start,
                "end_date": end,
            },
        ),
        _function(
            "refrigerated_temperature",
            "For refrigerated assets on one day: the daily average temperature and each distinct temperature alert reading "
            "(temperature_high alerts and any E315 error code).",
            {
                "region": region,
                "date": day,
                "asset_id": {"type": ["string", "null"], "description": "Optional filter. One asset ID from the registry, or null for all refrigerated assets in scope. When an asset is given, region is ignored."},
            },
        ),
        _function(
            "zero_trip_assets",
            "Assets whose recorded trip_count is 0 on one day, with their engine hours that day. Also reports how many assets in scope have a trip count recorded.",
            {"region": region, "date": day},
        ),
        _function(
            "maintenance_follow_up",
            "Across assets over an inclusive date range: alerts that recur (2 or more distinct events of the same type or error code "
            "for one asset) with the corroborating daily metrics for those assets (trips, idle minutes, engine hours, minimum voltage, "
            "average temperature), plus a list of alerts that occurred only once. Use the table coverage dates when the user gives no range.",
            {"start_date": start, "end_date": end, "region": region},
        ),
    ]


# --- direct rendering of list results --------------------------------------------------
_NEEDS_A_MODEL = re.compile(r"\b(why|how|explain\w*|compar\w*|summar\w*|caus\w*|reason\w*|trend\w*|should)\b", re.I)


def can_render_directly(results: list[dict], user_text: str = "", names_asset: bool = False) -> bool:
    """True when one ranking or list is, as it stands, what the user asked for.

    Everything else goes back to the model: several operations, a question about one named
    asset, or a question that asks for a reason, a count, a comparison or a summary. Seen live:
    "What was A110's idle time on two dates?" came back as two full rankings.
    """
    if len(results) != 1 or results[0].get("tool") not in LIST_TOOLS or "error" in results[0]:
        return False
    return not names_asset and not _NEEDS_A_MODEL.search(user_text)


def render_rows(results: list[dict]) -> tuple[str, list[dict]]:
    """Turn ranking/list results into the answer text without another model call."""
    parts, sources = [], []
    for result in results:
        filters = result["filters"]
        where = f"the {filters['region']} region" if filters.get("region") else "all regions"
        lines = []
        if result["tool"] == "top_idle_assets":
            if result["rows"]:
                lines.append(f"Top {len(result['rows'])} assets by idle time on {filters['date']} ({where}):")
                lines += [f"{r['rank']}. {r['asset_id']} ({r['asset_name']}, {r['region']}): {_num(r['idle_minutes'])} idle minutes" for r in result["rows"]]
            else:
                lines.append(f"No idle-time ranking is available for {filters['date']} ({where}).")
        else:
            scope = result["scope"]
            if result["rows"]:
                lines.append(f"Assets with a recorded trip count of 0 on {filters['date']} ({where}):")
                lines += [f"- {r['asset_id']} ({r['asset_name']}, {r['device_model']}): 0 trips, {_num(r['engine_hours'])} engine hours" for r in result["rows"]]
            elif scope["assets_with_trip_count_recorded"]:
                lines.append(f"No asset in {where} has a recorded trip count of 0 on {filters['date']}.")
            else:
                lines.append(f"Zero-trip assets cannot be determined for {filters['date']} ({where}).")
            if scope["assets_with_trip_count_recorded"]:
                lines.append(f"{scope['assets_with_trip_count_recorded']} of {scope['assets_in_registry']} registered assets in scope "
                             "have a trip count recorded for that date.")
        lines += [f"Note: {gap}" for gap in result["gaps"]]
        parts.append("\n".join(lines))
        sources += [s for s in result["sources"] if s not in sources]
    return "\n\n".join(parts), [{"source": source, "section": None} for source in sources]


def _num(value) -> str:
    if value is None:
        return "not recorded"
    return str(int(value)) if float(value).is_integer() else str(value)
