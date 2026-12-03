"""Чтение строк выгрузки мониторинга из БД."""

from __future__ import annotations

import json
import logging
import sqlite3
from typing import Any

from portal_analysis.api_snapshot_normalizer import api_snapshot_to_portal_row
from portal_analysis.portal_checker import calc_portal_score_v2

from .constants import _ISSUE_LABELS, _SOURCE_LABELS, _STATUS_LABELS
from .payload import _first_text, _flatten_payload, _payload_value
from .recommendations import _traffic_light_recommendations

logger = logging.getLogger(__name__)


def _calc_diagnostics(
    payload: Any,
    conn: sqlite3.Connection,
    global_id: Any,
) -> dict[str, Any] | None:
    """Считает V2-оценку по API-снимку; при ошибке возвращает None."""
    if not isinstance(payload, dict) or not payload:
        return None

    try:
        return calc_portal_score_v2(
            api_snapshot_to_portal_row(payload),
            conn,
        )
    except Exception:
        logger.exception(
            "Не удалось рассчитать V2-оценку по снимку: global_id=%s",
            global_id,
        )
        return None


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
            assignments.municipality_raw,
            assignments.manager_name,
            assignments.assignment_source,
            assignments.match_status,
            open_issues.issue_type AS open_issue_type,
            open_issues.details AS open_issue_details
        FROM latest_snapshots AS latest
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

        issue = _ISSUE_LABELS.get(row["open_issue_type"])
        details = _first_text(row["open_issue_details"])
        if issue and details:
            issue = f"{issue}: {details}"
        elif details:
            issue = details

        diagnostics = _calc_diagnostics(payload, conn, row["global_id"])

        v2_value = None
        if diagnostics is not None and diagnostics.get("score") is not None:
            v2_value = f"{diagnostics['score']}%"
            if row["fetched_at_utc"]:
                v2_value += f" ({row['fetched_at_utc']})"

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
