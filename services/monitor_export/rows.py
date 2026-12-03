"""Чтение строк выгрузки мониторинга из БД."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from portal_analysis.api_snapshot_normalizer import api_snapshot_to_portal_row
from portal_analysis.portal_checker import calc_portal_score_v2

from .constants import _ISSUE_LABELS, _SOURCE_LABELS, _STATUS_LABELS
from .payload import _first_text, _flatten_payload, _payload_value
from .recommendations import _traffic_light_recommendations


def _read_export_rows(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        WITH latest_snapshot_ids AS (
            SELECT global_id, MAX(id) AS snapshot_id
            FROM investmap_rf_card_snapshots
            GROUP BY global_id
        ),
        latest_snapshots AS (
            SELECT
                snapshots.id AS snapshot_id,
                snapshots.global_id,
                snapshots.payload_json,
                snapshots.fetched_at_utc,
                snapshots.filling_level
            FROM investmap_rf_card_snapshots AS snapshots
            INNER JOIN latest_snapshot_ids
                ON latest_snapshot_ids.snapshot_id = snapshots.id
        ),
        latest_v2_snapshot_ids AS (
            SELECT snapshots.site_id, MAX(snapshots.run_id) AS run_id
            FROM portal_analysis_site_snapshots AS snapshots
            INNER JOIN portal_analysis_runs AS runs
                ON runs.id = snapshots.run_id
            WHERE COALESCE(runs.source_label, '') != 'manual_reanalyze_latest_snapshots'
            GROUP BY snapshots.site_id
        ),
        latest_v2 AS (
            SELECT
                snapshots.site_id,
                snapshots.score_percent,
                snapshots.analysis_status,
                runs.created_at AS analyzed_at_utc
            FROM portal_analysis_site_snapshots AS snapshots
            INNER JOIN latest_v2_snapshot_ids
                ON latest_v2_snapshot_ids.site_id = snapshots.site_id
               AND latest_v2_snapshot_ids.run_id = snapshots.run_id
            INNER JOIN portal_analysis_runs AS runs
                ON runs.id = snapshots.run_id
        ),
        assignments AS (
            SELECT
                global_id,
                municipality_raw,
                manager_name,
                assignment_source,
                match_status
            FROM investmap_rf_card_manager_assignments
        ),
        latest_open_issue_ids AS (
            SELECT global_id, MAX(id) AS issue_id
            FROM investmap_rf_manager_match_issues
            WHERE is_resolved = 0
            GROUP BY global_id
        ),
        open_issues AS (
            SELECT
                issues.global_id,
                issues.issue_type,
                issues.details
            FROM investmap_rf_manager_match_issues AS issues
            INNER JOIN latest_open_issue_ids
                ON latest_open_issue_ids.issue_id = issues.id
        )
        SELECT
            latest.global_id,
            latest.payload_json,
            latest.fetched_at_utc,
            latest.filling_level,
            latest_v2.score_percent AS v2_score,
            latest_v2.analysis_status AS v2_analysis_status,
            latest_v2.analyzed_at_utc AS v2_analyzed_at_utc,
            assignments.municipality_raw,
            assignments.manager_name,
            assignments.assignment_source,
            assignments.match_status,
            open_issues.issue_type AS open_issue_type,
            open_issues.details AS open_issue_details
        FROM latest_snapshots AS latest
        LEFT JOIN latest_v2
            ON latest_v2.site_id = CAST(latest.global_id AS TEXT)
        LEFT JOIN assignments
            ON assignments.global_id = latest.global_id
        LEFT JOIN open_issues
            ON open_issues.global_id = latest.global_id
        ORDER BY latest.global_id ASC
        """
    ).fetchall()

    export_rows: list[dict[str, Any]] = []

    for row in rows:
        payload: Any = None

        try:
            payload = json.loads(row["payload_json"])
        except (TypeError, ValueError):
            payload = None

        municipality = (
            _first_text(row["municipality_raw"])
            or _payload_value(payload, "municipality", "municipality_name")
        )

        name = _payload_value(
            payload,
            "name",
            "title",
            "object_name",
            "site_name",
            "siteName",
            "investment_site_name",
        )

        v2_value = None
        if row["v2_analysis_status"] == "ok" and row["v2_score"] is not None:
            v2_value = f"{row['v2_score']}%"
            if row["v2_analyzed_at_utc"]:
                v2_value += f" ({row['v2_analyzed_at_utc']})"

        issue = _ISSUE_LABELS.get(row["open_issue_type"])
        details = _first_text(row["open_issue_details"])
        if issue and details:
            issue = f"{issue}: {details}"
        elif details:
            issue = details
        diagnostics = None
        if payload and row["v2_analysis_status"] == "ok":
            diagnostics = calc_portal_score_v2(
                api_snapshot_to_portal_row(payload),
                conn,
            )

        green_recommendations, yellow_recommendations, red_recommendations = (
            _traffic_light_recommendations(diagnostics)
        )
        export_rows.append(
            {
                "global_id": row["global_id"],
                "name": name,
                "municipality": municipality,
                "manager_name": _first_text(row["manager_name"]),
                "assignment_source": _SOURCE_LABELS.get(
                    row["assignment_source"],
                    _first_text(row["assignment_source"]),
                ),
                "match_status": _STATUS_LABELS.get(
                    row["match_status"],
                    _first_text(row["match_status"]),
                ),
                "open_issue": issue,
                "fetched_at_utc": row["fetched_at_utc"],
                "filling_level": row["filling_level"],
                "v2_value": v2_value,
                "green_recommendations": green_recommendations,
                "yellow_recommendations": yellow_recommendations,
                "red_recommendations": red_recommendations,
                "api_fields": _flatten_payload(payload) if payload else {},
            }
        )

    return export_rows
