import sqlite3
import unittest

from services.investmap_rf_removal_reasons import (
    OTHER_TEXT_MAX_LENGTH,
    REASON_OTHER,
    REASON_RENT,
    REASON_SALE,
    RemovalReasonError,
    apply_removal_reason,
    ensure_removal_reason_columns,
    get_removal_reason_stats,
    parse_removal_reason,
)

_EVENTS_SCHEMA = """
CREATE TABLE investmap_rf_monitor_registry_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    global_id INTEGER NOT NULL,
    event_type TEXT NOT NULL,
    reason TEXT,
    changed_by_user_id INTEGER
);
"""


def _add_event(conn, global_id, event_type, reason=None):
    conn.execute(
        "INSERT INTO investmap_rf_monitor_registry_events "
        "(global_id, event_type, reason) VALUES (?, ?, ?)",
        (global_id, event_type, reason),
    )


class ParseRemovalReasonTest(unittest.TestCase):
    def test_sale_and_rent_do_not_need_text(self):
        sale = parse_removal_reason("sale", "игнорируется")
        rent = parse_removal_reason(" RENT ")

        self.assertEqual((sale.code, sale.text), (REASON_SALE, None))
        self.assertEqual((rent.code, rent.text), (REASON_RENT, None))
        self.assertEqual(sale.description, "Продажа")
        self.assertEqual(rent.description, "Аренда")

    def test_other_requires_text_and_normalizes_spaces(self):
        reason = parse_removal_reason("other", "  Слияние   лотов ")

        self.assertEqual(reason.code, REASON_OTHER)
        self.assertEqual(reason.text, "Слияние лотов")
        self.assertEqual(reason.description, "Другое: Слияние лотов")

    def test_invalid_input_is_rejected(self):
        for code, text in (
            (None, None),
            ("", None),
            ("gift", None),
            ("other", ""),
            ("other", "   "),
            ("other", "а" * (OTHER_TEXT_MAX_LENGTH + 1)),
        ):
            with self.subTest(code=code, text=text):
                with self.assertRaises(RemovalReasonError):
                    parse_removal_reason(code, text)

    def test_error_is_value_error_for_existing_route_handlers(self):
        self.assertTrue(issubclass(RemovalReasonError, ValueError))


class RemovalReasonStorageTest(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(_EVENTS_SCHEMA)

    def tearDown(self):
        self.conn.close()

    def test_stats_before_columns_exist_count_events_as_unspecified(self):
        _add_event(self.conn, 1, "deactivated_api_not_found")
        _add_event(self.conn, 2, "activated")

        stats = get_removal_reason_stats(self.conn)

        self.assertEqual(stats["unspecified"], 1)
        self.assertEqual(stats["total"], 1)

    def test_apply_writes_code_text_and_reason_to_latest_event(self):
        _add_event(
            self.conn,
            1,
            "deactivated_api_not_found",
            "Внешний API вернул HTTP 404: карточка не найдена.",
        )

        apply_removal_reason(
            self.conn,
            global_id=1,
            event_type="deactivated_api_not_found",
            reason=parse_removal_reason("sale"),
        )

        row = self.conn.execute(
            "SELECT reason, removal_reason_code, removal_reason_text "
            "FROM investmap_rf_monitor_registry_events"
        ).fetchone()
        self.assertEqual(
            row["reason"],
            "Внешний API вернул HTTP 404: карточка не найдена. "
            "Причина: Продажа.",
        )
        self.assertEqual(row["removal_reason_code"], "sale")
        self.assertIsNone(row["removal_reason_text"])

    def test_apply_updates_only_latest_event_of_card(self):
        _add_event(self.conn, 1, "deactivated_operator_not_found", "Старое.")
        _add_event(self.conn, 1, "deactivated_operator_not_found", "Новое.")

        apply_removal_reason(
            self.conn,
            global_id=1,
            event_type="deactivated_operator_not_found",
            reason=parse_removal_reason("other", "Закрыта"),
        )

        rows = self.conn.execute(
            "SELECT id, reason, removal_reason_code "
            "FROM investmap_rf_monitor_registry_events ORDER BY id"
        ).fetchall()
        self.assertIsNone(rows[0]["removal_reason_code"])
        self.assertEqual(rows[0]["reason"], "Старое.")
        self.assertEqual(rows[1]["removal_reason_code"], "other")
        self.assertEqual(rows[1]["reason"], "Новое. Причина: Другое: Закрыта.")

    def test_apply_rejects_foreign_event_type_and_missing_event(self):
        with self.assertRaises(ValueError):
            apply_removal_reason(
                self.conn,
                global_id=1,
                event_type="activated",
                reason=parse_removal_reason("sale"),
            )

        with self.assertRaises(RuntimeError):
            apply_removal_reason(
                self.conn,
                global_id=1,
                event_type="deactivated_api_not_found",
                reason=parse_removal_reason("sale"),
            )

    def test_stats_group_by_reason(self):
        for global_id, event_type, reason in (
            (1, "deactivated_api_not_found", "sale"),
            (2, "deactivated_api_not_found", "sale"),
            (3, "deactivated_operator_not_found", "rent"),
            (4, "deactivated_operator_not_found", "other"),
        ):
            _add_event(self.conn, global_id, event_type)
            apply_removal_reason(
                self.conn,
                global_id=global_id,
                event_type=event_type,
                reason=parse_removal_reason(reason, "Иная причина"),
            )
        _add_event(self.conn, 5, "deactivated_api_not_found")
        _add_event(self.conn, 6, "activated")

        stats = get_removal_reason_stats(self.conn)

        self.assertEqual(stats["sale"], 2)
        self.assertEqual(stats["rent"], 1)
        self.assertEqual(stats["other"], 1)
        self.assertEqual(stats["unspecified"], 1)
        self.assertEqual(stats["total"], 5)

    def test_ensure_columns_is_idempotent(self):
        ensure_removal_reason_columns(self.conn)
        ensure_removal_reason_columns(self.conn)

        columns = {
            row[1]
            for row in self.conn.execute(
                "PRAGMA table_info(investmap_rf_monitor_registry_events)"
            )
        }
        self.assertIn("removal_reason_code", columns)
        self.assertIn("removal_reason_text", columns)


if __name__ == "__main__":
    unittest.main()
