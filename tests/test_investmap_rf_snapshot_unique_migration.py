import sqlite3
import unittest

from db_migrations.investmap_rf import (
    _migrate_investmap_rf_snapshot_tables,
    _snapshots_have_unique_pair,
)
from services.investmap_rf_client import InvestmapRfCard
from services.investmap_rf_snapshot_store import save_card_snapshot


_LEGACY_SCHEMA = """
CREATE TABLE investmap_rf_card_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    global_id INTEGER NOT NULL,
    payload_json TEXT NOT NULL,
    payload_sha256 TEXT NOT NULL,
    fetched_at_utc TEXT NOT NULL,
    filling_level INTEGER,
    region_code INTEGER,
    UNIQUE(global_id, payload_sha256)
);

CREATE INDEX idx_investmap_rf_snapshots_card_fetched
    ON investmap_rf_card_snapshots(global_id, fetched_at_utc);

CREATE TABLE investmap_rf_card_changes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    global_id INTEGER NOT NULL,
    previous_snapshot_id INTEGER NOT NULL,
    current_snapshot_id INTEGER NOT NULL,
    field_path TEXT NOT NULL,
    old_value_json TEXT,
    new_value_json TEXT,
    detected_at_utc TEXT NOT NULL,
    FOREIGN KEY (previous_snapshot_id)
        REFERENCES investmap_rf_card_snapshots(id),
    FOREIGN KEY (current_snapshot_id)
        REFERENCES investmap_rf_card_snapshots(id)
);
"""


def _card(payload):
    return InvestmapRfCard(
        global_id=payload["id"],
        filling_level=payload.get("fillingLevel"),
        region_code=payload.get("regionCode"),
        regions=payload.get("regions", []),
        payload=payload,
    )


def _connect():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    return conn


def _insert_snapshot(conn, global_id, sha, fetched_at):
    conn.execute(
        """
        INSERT INTO investmap_rf_card_snapshots (
            global_id, payload_json, payload_sha256, fetched_at_utc,
            filling_level, region_code
        )
        VALUES (?, '{}', ?, ?, 87, 52)
        """,
        (global_id, sha, fetched_at),
    )


class SnapshotUniqueMigrationTest(unittest.TestCase):
    def test_fresh_database_has_no_unique_pair(self):
        conn = _connect()
        self.addCleanup(conn.close)

        _migrate_investmap_rf_snapshot_tables(conn)
        _migrate_investmap_rf_snapshot_tables(conn)

        self.assertFalse(_snapshots_have_unique_pair(conn))

    def test_legacy_table_is_rebuilt_with_data_and_references(self):
        for foreign_keys in (0, 1):
            with self.subTest(foreign_keys=foreign_keys):
                conn = _connect()
                self.addCleanup(conn.close)
                conn.executescript(_LEGACY_SCHEMA)
                _insert_snapshot(conn, 5, "a", "2026-01-01")
                _insert_snapshot(conn, 5, "b", "2026-01-02")
                _insert_snapshot(conn, 7, "a", "2026-01-03")
                conn.execute(
                    """
                    INSERT INTO investmap_rf_card_changes (
                        global_id, previous_snapshot_id, current_snapshot_id,
                        field_path, detected_at_utc
                    )
                    VALUES (5, 1, 2, '/x', '2026-01-02')
                    """
                )
                conn.execute(
                    "DELETE FROM investmap_rf_card_snapshots WHERE id = 3"
                )
                conn.commit()
                conn.execute(f"PRAGMA foreign_keys = {foreign_keys}")

                self.assertTrue(_snapshots_have_unique_pair(conn))

                _migrate_investmap_rf_snapshot_tables(conn)
                _migrate_investmap_rf_snapshot_tables(conn)

                self.assertFalse(_snapshots_have_unique_pair(conn))
                self.assertEqual(
                    conn.execute("PRAGMA foreign_keys").fetchone()[0],
                    foreign_keys,
                )
                self.assertEqual(
                    [
                        row[0]
                        for row in conn.execute(
                            "SELECT id FROM investmap_rf_card_snapshots "
                            "ORDER BY id"
                        )
                    ],
                    [1, 2],
                )
                change = conn.execute(
                    "SELECT previous_snapshot_id, current_snapshot_id "
                    "FROM investmap_rf_card_changes"
                ).fetchone()
                self.assertEqual(
                    (change[0], change[1]),
                    (1, 2),
                )
                self.assertEqual(
                    conn.execute("PRAGMA foreign_key_check").fetchall(),
                    [],
                )

                _insert_snapshot(conn, 5, "a", "2026-01-04")
                new_id = conn.execute(
                    "SELECT MAX(id) FROM investmap_rf_card_snapshots"
                ).fetchone()[0]
                self.assertEqual(new_id, 4)


class SnapshotRevertToEarlierStateTest(unittest.TestCase):
    def setUp(self):
        self.conn = _connect()
        _migrate_investmap_rf_snapshot_tables(self.conn)

    def tearDown(self):
        self.conn.close()

    def test_return_to_earlier_payload_creates_new_snapshot(self):
        state_a = _card({"id": 1530885, "fillingLevel": 87})
        state_b = _card({"id": 1530885, "fillingLevel": 88})

        first = save_card_snapshot(self.conn, state_a)
        second = save_card_snapshot(self.conn, state_b)
        third = save_card_snapshot(self.conn, state_a)

        self.assertTrue(first.is_new_snapshot)
        self.assertTrue(second.is_new_snapshot)
        self.assertTrue(third.is_new_snapshot)
        self.assertEqual(third.changes_count, 1)
        self.assertGreater(third.snapshot_id, second.snapshot_id)

        snapshots_count = self.conn.execute(
            "SELECT COUNT(*) FROM investmap_rf_card_snapshots"
        ).fetchone()[0]
        self.assertEqual(snapshots_count, 3)

        changes_count = self.conn.execute(
            "SELECT COUNT(*) FROM investmap_rf_card_changes"
        ).fetchone()[0]
        self.assertEqual(changes_count, 2)

    def test_same_payload_in_a_row_is_still_not_duplicated(self):
        card = _card({"id": 1530885, "fillingLevel": 87})

        first = save_card_snapshot(self.conn, card)
        second = save_card_snapshot(self.conn, card)

        self.assertTrue(first.is_new_snapshot)
        self.assertFalse(second.is_new_snapshot)
        self.assertEqual(second.snapshot_id, first.snapshot_id)


if __name__ == "__main__":
    unittest.main()
