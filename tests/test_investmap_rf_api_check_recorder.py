import sqlite3
import unittest
from types import SimpleNamespace

from services.investmap_rf_api_check_recorder import record_report_api_checks

_SCHEMA = """
CREATE TABLE investmap_rf_monitored_cards (
    global_id INTEGER PRIMARY KEY,
    is_active INTEGER NOT NULL DEFAULT 1,
    source_filename TEXT,
    last_source_status TEXT,
    last_api_check_at_utc TEXT,
    last_api_check_status TEXT,
    last_api_check_error TEXT,
    api_not_found_pending_decision INTEGER NOT NULL DEFAULT 0,
    api_not_found_detected_at_utc TEXT
);
CREATE TABLE investmap_rf_monitor_registry_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    global_id INTEGER NOT NULL,
    event_type TEXT NOT NULL,
    previous_status TEXT,
    current_status TEXT,
    source_filename TEXT,
    occurred_at_utc TEXT,
    reason TEXT,
    changed_by_user_id INTEGER
);
"""


def _item(global_id, status, error=None):
    return SimpleNamespace(global_id=global_id, status=status, error=error)


class RecordReportApiChecksTest(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(_SCHEMA)
        for global_id in (1, 2, 3, 4, 5):
            self.conn.execute(
                "INSERT INTO investmap_rf_monitored_cards (global_id) VALUES (?)",
                (global_id,),
            )
        self.conn.execute(
            "INSERT INTO investmap_rf_monitored_cards (global_id, is_active) VALUES (9, 0)"
        )

    def _card(self, global_id):
        return self.conn.execute(
            "SELECT * FROM investmap_rf_monitored_cards WHERE global_id = ?",
            (global_id,),
        ).fetchone()

    def test_success_new_and_unchanged_update_check_fields(self):
        counts = record_report_api_checks(
            self.conn,
            SimpleNamespace(items=[_item(1, "new"), _item(2, "unchanged")]),
        )

        self.assertEqual(counts["success"], 2)
        for global_id in (1, 2):
            card = self._card(global_id)
            self.assertEqual(card["last_api_check_status"], "success")
            self.assertIsNotNone(card["last_api_check_at_utc"])

    def test_error_is_recorded(self):
        counts = record_report_api_checks(
            self.conn,
            SimpleNamespace(items=[_item(3, "error", "HTTP 500")]),
        )

        card = self._card(3)
        self.assertEqual(counts["error"], 1)
        self.assertEqual(card["last_api_check_status"], "error")
        self.assertEqual(card["last_api_check_error"], "HTTP 500")

    def test_not_found_sets_pending_once_and_not_duplicated(self):
        report = SimpleNamespace(items=[_item(4, "error", "HTTP 404 not found")])

        first = record_report_api_checks(self.conn, report)
        second = record_report_api_checks(self.conn, report)

        card = self._card(4)
        events = self.conn.execute(
            "SELECT COUNT(*) FROM investmap_rf_monitor_registry_events WHERE global_id = 4"
        ).fetchone()[0]
        self.assertEqual(first["not_found"], 1)
        self.assertEqual(second["skipped"], 1)
        self.assertEqual(card["last_api_check_status"], "not_found_pending")
        self.assertEqual(card["api_not_found_pending_decision"], 1)
        self.assertEqual(events, 1)

    def test_inactive_and_unknown_cards_are_skipped(self):
        counts = record_report_api_checks(
            self.conn,
            SimpleNamespace(items=[_item(9, "new"), _item(777, "new")]),
        )

        self.assertEqual(counts["skipped"], 2)
        self.assertEqual(counts["failed"], 0)
        self.assertIsNone(self._card(9)["last_api_check_status"])

    def test_unknown_status_is_skipped(self):
        counts = record_report_api_checks(
            self.conn, SimpleNamespace(items=[_item(5, "other")])
        )
        self.assertEqual(counts["skipped"], 1)
        self.assertIsNone(self._card(5)["last_api_check_status"])

    def test_database_error_does_not_raise(self):
        broken = sqlite3.connect(":memory:")
        broken.row_factory = sqlite3.Row

        counts = record_report_api_checks(
            broken, SimpleNamespace(items=[_item(1, "new")])
        )

        self.assertEqual(counts["failed"], 1)

    def test_report_without_items_is_ok(self):
        counts = record_report_api_checks(self.conn, SimpleNamespace())
        self.assertEqual(sum(counts.values()), 0)


if __name__ == "__main__":
    unittest.main()
