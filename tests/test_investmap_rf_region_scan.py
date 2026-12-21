import json
import sqlite3
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from services import investmap_rf_region_scan as scan
from services.investmap_rf_client import (
    InvestmapRfClientError,
    InvestmapRfNotFoundError,
)

_REGISTRY_SCHEMA = """
CREATE TABLE investmap_rf_monitored_cards (
    global_id INTEGER PRIMARY KEY,
    is_active INTEGER NOT NULL DEFAULT 1
);
"""
_NOW = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)


class _Db:
    """Общая in-memory БД с отдельными «соединениями» для кода под тестом."""

    def __init__(self):
        self.base = sqlite3.connect(":memory:", check_same_thread=False)
        self.base.row_factory = sqlite3.Row
        self.base.executescript(_REGISTRY_SCHEMA)

    def add_registry(self, *ids, active=1):
        for global_id in ids:
            self.base.execute(
                "INSERT INTO investmap_rf_monitored_cards VALUES (?, ?)",
                (global_id, active),
            )
        self.base.commit()

    def get_connection(self):
        return _Conn(self.base)


class _Conn:
    def __init__(self, conn):
        self._conn = conn

    def __getattr__(self, name):
        return getattr(self._conn, name)

    def close(self):
        pass


def _card(payload, region=52):
    return SimpleNamespace(payload=payload, region_code=region)


class SearchRegionIdsTest(unittest.TestCase):
    def test_collects_ids_and_expands_grouped_cells(self):
        calls = []

        def post(body):
            calls.append(body)
            if body["zoomLevel"] == scan.ZOOM_WIDE and body["isOtherVisibility"]:
                return [
                    {"globalId": 1, "count": 1, "latitude": 56.0, "longitude": 44.0},
                    {"count": 2, "latitude": 56.1, "longitude": 44.1},
                    {"globalId": 2, "count": 2, "latitude": 56.1, "longitude": 44.1},
                ]
            if body["zoomLevel"] == scan.ZOOM_CELL and body["isOtherVisibility"]:
                return [{"globalId": 3}, {"globalId": 4}, {"noid": 1}]
            return []

        ids = scan.search_region_ids(post, sleep=lambda _: None)

        self.assertEqual(ids, {1, 2, 3, 4})
        cell_calls = [c for c in calls if c["zoomLevel"] == scan.ZOOM_CELL]
        self.assertEqual(len(cell_calls), 3)
        self.assertTrue(all(c["regionIds"] == [52] for c in calls))
        self.assertTrue(all(c["disableRegionClustering"] for c in calls))

    def test_non_list_response_is_ignored(self):
        ids = scan.search_region_ids(lambda body: {"error": 1}, sleep=lambda _: None)
        self.assertEqual(ids, set())


class ClassifyTest(unittest.TestCase):
    def _classify(self, platform, domrf):
        def fetch_platform(global_id):
            value = platform[global_id]
            if isinstance(value, Exception):
                raise value
            return value

        return scan.classify_new_ids(
            set(platform),
            fetch_platform=fetch_platform,
            fetch_domrf=lambda global_id: domrf.get(global_id),
            sleep=lambda _: None,
        )

    def test_private_domrf_regular_and_ignored(self):
        not_found = InvestmapRfNotFoundError("404")
        result = self._classify(
            {
                10: _card({"isPrivate": True, "siteStatus": 0, "siteName": "Ч"}),
                11: _card({"isPrivate": False, "siteStatus": "Free"}),
                12: _card({"isPrivate": False, "siteStatus": 0}),
                13: _card({"isPrivate": True}, region=77),
                20: not_found,
                21: not_found,
                22: not_found,
            },
            {
                20: {"regionCode": 52, "addressObject": "Адрес"},
                21: {"regionCode": 77},
            },
        )

        self.assertEqual(list(result[scan.CATEGORY_PRIVATE]), [10])
        self.assertEqual(list(result[scan.CATEGORY_DOMRF]), [20])
        self.assertEqual(result["regular_candidates"], [11])
        self.assertEqual(sorted(result["ignored"]), [12, 13, 21, 22])
        self.assertEqual(result["errors"], [])

    def test_unexpected_error_is_collected(self):
        result = self._classify(
            {30: InvestmapRfClientError("сеть")}, {}
        )
        self.assertEqual(result["errors"], [30])

    def test_photos_are_replaced_by_count(self):
        result = self._classify(
            {40: InvestmapRfNotFoundError("404")},
            {40: {"regionCode": 52, "objectPhotos": ["a", "b", "c"]}},
        )
        self.assertEqual(
            result[scan.CATEGORY_DOMRF][40]["objectPhotos"], {"count": 3}
        )


class RefreshTest(unittest.TestCase):
    def setUp(self):
        self.db = _Db()
        self.db.add_registry(*range(1, 11))

    def _refresh(self, found_ids, platform, domrf):
        post = lambda body: (
            [{"globalId": i} for i in found_ids]
            if body["isOtherVisibility"] and body["zoomLevel"] == scan.ZOOM_WIDE
            else []
        )

        def fetch_platform(global_id):
            value = platform[global_id]
            if isinstance(value, Exception):
                raise value
            return value

        return scan.refresh_external_objects(
            self.db.get_connection,
            now=_NOW,
            post=post,
            fetch_platform=fetch_platform,
            fetch_domrf=lambda global_id: domrf.get(global_id),
            sleep=lambda _: None,
        )

    def _items(self, category):
        data = scan.get_external_objects(self.db.base)
        return {i["global_id"]: i for i in data[category]["items"]}

    def test_saves_new_objects_and_log(self):
        not_found = InvestmapRfNotFoundError("404")
        result = self._refresh(
            list(range(1, 11)) + [100, 200],
            {
                100: _card({"isPrivate": True, "siteName": "Частная"}),
                200: not_found,
            },
            {200: {"regionCode": 52, "addressObject": "Лот"}},
        )

        self.assertEqual(result["status"], "completed")
        self.assertEqual((result["domrf"], result["private"]), (1, 1))
        self.assertTrue(result["pruned"])
        self.assertEqual(self._items(scan.CATEGORY_PRIVATE)[100]["name"], "Частная")
        self.assertEqual(self._items(scan.CATEGORY_DOMRF)[200]["name"], "Лот")
        last = scan.get_external_objects(self.db.base)["last_scan"]
        self.assertEqual(last["status"], "completed")

    def test_missing_objects_are_deleted(self):
        not_found = InvestmapRfNotFoundError("404")
        self._refresh(
            list(range(1, 11)) + [200, 201],
            {200: not_found, 201: not_found},
            {
                200: {"regionCode": 52, "addressObject": "A"},
                201: {"regionCode": 52, "addressObject": "B"},
            },
        )
        self._refresh(
            list(range(1, 11)) + [200],
            {200: not_found},
            {200: {"regionCode": 52, "addressObject": "A2"}},
        )

        items = self._items(scan.CATEGORY_DOMRF)
        self.assertEqual(list(items), [200])
        self.assertEqual(items[200]["name"], "A2")

    def test_first_seen_is_kept_on_update(self):
        not_found = InvestmapRfNotFoundError("404")
        args = (
            list(range(1, 11)) + [200],
            {200: not_found},
            {200: {"regionCode": 52, "addressObject": "A"}},
        )
        self._refresh(*args)
        self.db.base.execute(
            "UPDATE investmap_rf_external_objects SET first_seen_at_utc = '2020-01-01T00:00:00+00:00'"
        )
        self._refresh(*args)

        item = self._items(scan.CATEGORY_DOMRF)[200]
        self.assertEqual(item["first_seen_at_utc"], "2020-01-01T00:00:00+00:00")

    def test_low_coverage_does_not_delete(self):
        not_found = InvestmapRfNotFoundError("404")
        self._refresh(
            list(range(1, 11)) + [200],
            {200: not_found},
            {200: {"regionCode": 52, "addressObject": "A"}},
        )
        result = self._refresh([1, 2], {}, {})

        self.assertFalse(result["pruned"])
        self.assertIn(200, self._items(scan.CATEGORY_DOMRF))

    def test_card_error_does_not_delete(self):
        not_found = InvestmapRfNotFoundError("404")
        self._refresh(
            list(range(1, 11)) + [200],
            {200: not_found},
            {200: {"regionCode": 52, "addressObject": "A"}},
        )
        result = self._refresh(
            list(range(1, 11)) + [300],
            {300: InvestmapRfClientError("сеть")},
            {},
        )

        self.assertFalse(result["pruned"])
        self.assertEqual(result["errors"], 1)
        self.assertIn(200, self._items(scan.CATEGORY_DOMRF))

    def test_search_failure_keeps_data_and_logs_failure(self):
        not_found = InvestmapRfNotFoundError("404")
        self._refresh(
            list(range(1, 11)) + [200],
            {200: not_found},
            {200: {"regionCode": 52, "addressObject": "A"}},
        )

        def broken_post(body):
            raise InvestmapRfClientError("API недоступен")

        result = scan.refresh_external_objects(
            self.db.get_connection, now=_NOW, post=broken_post, sleep=lambda _: None
        )

        self.assertEqual(result["status"], "failed")
        self.assertIn(200, self._items(scan.CATEGORY_DOMRF))
        last = scan.get_external_objects(self.db.base)["last_scan"]
        self.assertEqual(last["status"], "failed")
        self.assertIn("API недоступен", last["error"])

    def test_object_added_to_registry_disappears(self):
        self._refresh(
            list(range(1, 11)) + [100],
            {100: _card({"isPrivate": True, "siteName": "Ч"})},
            {},
        )
        self.db.add_registry(100)
        self._refresh(list(range(1, 11)) + [100], {}, {})

        self.assertEqual(self._items(scan.CATEGORY_PRIVATE), {})

    def test_personal_data_is_masked_for_individuals(self):
        self._refresh(
            list(range(1, 11)) + [100],
            {
                100: _card(
                    {
                        "isPrivate": True,
                        "siteName": "Участок",
                        "nameOwner": "Иванов Иван Иванович",
                        "inn": "123456789012",
                        "objectOwnershipFormat": [
                            "Индивидуальная собственность физического лица"
                        ],
                    }
                )
            },
            {},
        )

        payload = self._items(scan.CATEGORY_PRIVATE)[100]["payload"]
        self.assertEqual(payload["nameOwner"], "Физическое лицо")
        self.assertNotIn("inn", payload)

    def test_legal_entity_owner_is_kept(self):
        self._refresh(
            list(range(1, 11)) + [100],
            {
                100: _card(
                    {
                        "isPrivate": True,
                        "nameOwner": 'ООО "Горизонт-А"',
                        "inn": "5202010843",
                        "objectOwnershipFormat": [
                            "Индивидуальная собственность юридического лица"
                        ],
                    }
                )
            },
            {},
        )

        payload = self._items(scan.CATEGORY_PRIVATE)[100]["payload"]
        self.assertEqual(payload["inn"], "5202010843")


class MaybeRefreshTest(unittest.TestCase):
    def setUp(self):
        self.db = _Db()
        self.started = []

    def _starter(self, get_connection):
        self.started.append(True)
        return True

    def _maybe(self, **kwargs):
        return scan.maybe_refresh_external_objects(
            self.db.get_connection, now=_NOW, starter=self._starter, **kwargs
        )

    def _log(self, status, started, finished=None):
        scan.ensure_tables(self.db.base)
        self.db.base.execute(
            "INSERT INTO investmap_rf_external_scans "
            "(started_at_utc, finished_at_utc, status) VALUES (?, ?, ?)",
            (started, finished, status),
        )
        self.db.base.commit()

    def test_first_run_starts_without_force(self):
        self.assertTrue(self._maybe())
        self.assertEqual(len(self.started), 1)

    def test_no_start_after_completed_scan_without_force(self):
        self._log("completed", "2026-12-20T09:00:00+00:00", "2026-12-20T09:02:00+00:00")
        self.assertFalse(self._maybe())

    def test_force_starts_even_after_completed_scan(self):
        self._log("completed", "2026-12-20T09:00:00+00:00", "2026-12-20T09:02:00+00:00")
        self.assertTrue(self._maybe(force=True))

    def test_recent_attempt_suppresses_start(self):
        recent = (_NOW - timedelta(minutes=5)).isoformat(timespec="seconds")
        self._log("failed", recent, recent)
        self.assertFalse(self._maybe())
        self.assertFalse(self._maybe(force=True))

    def test_running_lock_blocks_start(self):
        self.assertTrue(scan._refresh_lock.acquire(blocking=False))
        try:
            self.assertFalse(self._maybe(force=True))
        finally:
            scan._refresh_lock.release()


class EnsureTablesTest(unittest.TestCase):
    def test_idempotent(self):
        conn = sqlite3.connect(":memory:")
        scan.ensure_tables(conn)
        scan.ensure_tables(conn)
        names = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        self.assertIn("investmap_rf_external_objects", names)
        self.assertIn("investmap_rf_external_scans", names)


if __name__ == "__main__":
    unittest.main()
