import sqlite3
import unittest
from datetime import datetime, timezone

from services.investmap_rf_api_status import (
    CATEGORY_ERROR,
    CATEGORY_NO_RESULT,
    CATEGORY_STALE,
    get_api_status_overview,
)

_SCHEMA = """
CREATE TABLE investmap_rf_monitored_cards (
    global_id INTEGER PRIMARY KEY,
    is_active INTEGER NOT NULL DEFAULT 1,
    last_api_check_at_utc TEXT,
    last_api_check_status TEXT,
    last_api_check_error TEXT
);
CREATE TABLE investmap_rf_card_manager_assignments (
    global_id INTEGER PRIMARY KEY,
    manager_name TEXT
);
"""

_NOW = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)


class ApiStatusOverviewTest(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(_SCHEMA)

    def tearDown(self):
        self.conn.close()

    def _card(self, global_id, status, checked_at=None, error=None,
              active=1, manager=None):
        self.conn.execute(
            "INSERT INTO investmap_rf_monitored_cards VALUES (?, ?, ?, ?, ?)",
            (global_id, active, checked_at, status, error),
        )
        if manager:
            self.conn.execute(
                "INSERT INTO investmap_rf_card_manager_assignments "
                "VALUES (?, ?)",
                (global_id, manager),
            )

    def test_classifies_error_no_result_and_stale(self):
        self._card(1, "success", "2026-12-21T10:00:00+00:00")
        self._card(2, "success", "2026-12-17T10:00:00+00:00")
        self._card(3, "error", "2026-12-21T09:00:00+00:00", "Сбой TLS")
        self._card(4, None)
        self._card(5, "not_found_pending", "2026-12-21T09:00:00+00:00")

        result = get_api_status_overview(self.conn, now=_NOW)

        self.assertEqual(
            [(item["global_id"], item["category"]) for item in result["items"]],
            [
                (3, CATEGORY_ERROR),
                (4, CATEGORY_NO_RESULT),
                (2, CATEGORY_STALE),
            ],
        )
        self.assertEqual(result["counts"]["total"], 3)
        self.assertEqual(result["items"][0]["error"], "Сбой TLS")

    def test_three_day_boundary(self):
        self._card(1, "success", "2026-12-18T12:00:01+00:00")
        self._card(2, "success", "2026-12-18T11:59:59+00:00")

        result = get_api_status_overview(self.conn, now=_NOW)

        self.assertEqual([i["global_id"] for i in result["items"]], [2])

    def test_inactive_cards_are_ignored(self):
        self._card(1, "error", "2026-12-21T09:00:00+00:00", active=0)
        self._card(2, None, active=0)

        result = get_api_status_overview(self.conn, now=_NOW)

        self.assertEqual(result["counts"]["total"], 0)

    def test_manager_filter(self):
        self._card(1, "error", "2026-12-21T09:00:00+00:00", manager="Иванов")
        self._card(2, "error", "2026-12-21T09:00:00+00:00", manager="Петров")
        self._card(3, None)

        result = get_api_status_overview(
            self.conn, manager_name="Иванов", now=_NOW
        )

        self.assertEqual([i["global_id"] for i in result["items"]], [1])
        self.assertEqual(result["items"][0]["manager_name"], "Иванов")

    def test_success_with_unreadable_date_is_stale(self):
        self._card(1, "success", "не дата")
        self._card(2, "success", None)

        result = get_api_status_overview(self.conn, now=_NOW)

        self.assertEqual(result["counts"][CATEGORY_STALE], 2)

    def test_limit_marks_result_as_truncated(self):
        for global_id in range(1, 6):
            self._card(global_id, None)

        result = get_api_status_overview(self.conn, now=_NOW, limit=2)

        self.assertEqual(len(result["items"]), 2)
        self.assertTrue(result["is_truncated"])
        self.assertEqual(result["counts"]["total"], 5)

    def test_invalid_arguments_are_rejected(self):
        with self.assertRaises(ValueError):
            get_api_status_overview(self.conn, stale_days=0)

        with self.assertRaises(ValueError):
            get_api_status_overview(self.conn, limit=0)


if __name__ == "__main__":
    unittest.main()
