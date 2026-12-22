import sqlite3
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest import mock

from services import investmap_rf_new_platforms as np_mod
from services import investmap_rf_region_scan as scan

_NOW = datetime(2026, 12, 22, 9, 0, tzinfo=timezone.utc)


class _Db:
    def __init__(self):
        self.base = sqlite3.connect(":memory:", check_same_thread=False)
        self.base.row_factory = sqlite3.Row

    def get_connection(self):
        return _Conn(self.base)


class _Conn:
    def __init__(self, conn):
        self._conn = conn

    def __getattr__(self, name):
        return getattr(self._conn, name)

    def close(self):
        pass


def _card(payload):
    return SimpleNamespace(payload=payload, region_code=52)


class StoreAndGetTest(unittest.TestCase):
    def setUp(self):
        self.db = _Db()

    def _ids(self):
        return [i["global_id"] for i in np_mod.get_new_platforms(self.db.base)["items"]]

    def test_store_and_read(self):
        np_mod.store_new_platforms(
            self.db.base,
            {5: {"siteName": "Участок 5"}, 3: {"adressObject": "Адрес 3"}},
            prune=True,
            now_text="2026-12-22T09:00:00+00:00",
        )

        group = np_mod.get_new_platforms(self.db.base)
        self.assertEqual(group["count"], 2)
        self.assertEqual(group["label"], "Новые площадки")
        self.assertEqual([i["name"] for i in group["items"]], ["Адрес 3", "Участок 5"])

    def test_prune_removes_missing_only_when_requested(self):
        np_mod.store_new_platforms(
            self.db.base, {1: {}, 2: {}}, prune=True, now_text="t1"
        )
        np_mod.store_new_platforms(
            self.db.base, {2: {}}, prune=False, now_text="t2"
        )
        self.assertEqual(self._ids(), [1, 2])

        np_mod.store_new_platforms(
            self.db.base, {2: {}}, prune=True, now_text="t3"
        )
        self.assertEqual(self._ids(), [2])

    def test_first_seen_is_kept(self):
        np_mod.store_new_platforms(self.db.base, {1: {}}, prune=True, now_text="t1")
        np_mod.store_new_platforms(self.db.base, {1: {}}, prune=True, now_text="t2")

        item = np_mod.get_new_platforms(self.db.base)["items"][0]
        self.assertEqual(item["first_seen_at_utc"], "t1")
        self.assertEqual(item["last_seen_at_utc"], "t2")

    def test_individual_owner_is_masked_by_inn_length(self):
        np_mod.store_new_platforms(
            self.db.base,
            {
                1: {"nameOwner": "Африн Борис Александрович", "inn": "525900963412"},
                2: {"nameOwner": 'ООО "Ромашка"', "inn": "5259009634"},
            },
            prune=True,
            now_text="t",
        )

        items = {i["global_id"]: i["payload"] for i in np_mod.get_new_platforms(self.db.base)["items"]}
        self.assertEqual(items[1]["nameOwner"], "Физическое лицо")
        self.assertNotIn("inn", items[1])
        self.assertEqual(items[2]["inn"], "5259009634")


class RefreshNewPlatformsTest(unittest.TestCase):
    def setUp(self):
        self.db = _Db()

    def _ids(self):
        return [i["global_id"] for i in np_mod.get_new_platforms(self.db.base)["items"]]

    def _refresh(self, scan_result, fetch):
        return np_mod.refresh_new_platforms(
            self.db.get_connection,
            scan_result,
            fetch_platform=fetch,
            sleep=lambda _: None,
            now=_NOW,
        )

    def test_candidates_are_stored_and_missing_are_pruned(self):
        fetch = lambda gid: _card({"siteName": f"П{gid}", "objectPhotos": {"count": 2}})
        self._refresh({"status": "completed", "regular_candidates": [1, 2], "pruned": True}, fetch)
        self._refresh({"status": "completed", "regular_candidates": [2], "pruned": True}, fetch)

        self.assertEqual(self._ids(), [2])

    def test_no_prune_when_scan_was_not_pruned(self):
        fetch = lambda gid: _card({})
        self._refresh({"status": "completed", "regular_candidates": [1], "pruned": True}, fetch)
        self._refresh({"status": "completed", "regular_candidates": [], "pruned": False}, fetch)

        self.assertEqual(self._ids(), [1])

    def test_fetch_error_prevents_prune(self):
        def fetch(gid):
            if gid == 9:
                raise RuntimeError("сеть")
            return _card({})

        self._refresh({"status": "completed", "regular_candidates": [1], "pruned": True}, fetch)
        result = self._refresh(
            {"status": "completed", "regular_candidates": [9], "pruned": True}, fetch
        )

        self.assertEqual(result["errors"], 1)
        self.assertFalse(result["pruned"])
        self.assertEqual(self._ids(), [1])

    def test_failed_scan_is_skipped(self):
        result = self._refresh({"status": "failed"}, lambda gid: _card({}))
        self.assertEqual(result["status"], "skipped")


class RefreshAllTest(unittest.TestCase):
    def test_runs_scan_then_new_platforms_and_survives_errors(self):
        scan_result = {"status": "completed", "regular_candidates": [1]}

        with mock.patch.object(
            np_mod.scan, "refresh_external_objects", return_value=scan_result
        ) as scan_mock, mock.patch.object(
            np_mod, "refresh_new_platforms", side_effect=RuntimeError("boom")
        ) as new_mock:
            result = np_mod.refresh_all_external(lambda: None)

        self.assertIs(result, scan_result)
        scan_mock.assert_called_once()
        new_mock.assert_called_once()

    def test_start_returns_false_when_lock_is_held(self):
        self.assertTrue(scan._refresh_lock.acquire(blocking=False))
        try:
            self.assertFalse(np_mod.start_background_refresh_all(lambda: None))
        finally:
            scan._refresh_lock.release()


class AddToRegistryTest(unittest.TestCase):
    def setUp(self):
        self.db = _Db()
        np_mod.store_new_platforms(
            self.db.base, {10: {"siteName": "П"}}, prune=True, now_text="t"
        )
        self.logs = []

    def _ids(self):
        return [i["global_id"] for i in np_mod.get_new_platforms(self.db.base)["items"]]

    def _add(self, global_id=10, action="added", status="new", error=None,
             item_none=False, log_ok=True):
        item = None if item_none else SimpleNamespace(
            status=status, error=error, snapshot_id=77
        )

        def write_log(conn, user_id, name, detail=None):
            self.logs.append((user_id, name, detail))
            return log_ok

        return np_mod.add_new_platform_to_registry(
            self.db.base,
            global_id,
            5,
            activate=lambda conn, global_id: {"action": action},
            refresh=lambda conn, global_id: {"item": item},
            record_success=lambda conn, global_id: {},
            write_log=write_log,
        )

    def test_success_removes_from_list_and_logs(self):
        result = self._add()

        self.assertEqual(result["status"], "new")
        self.assertIn("создан первый снимок", result["message"])
        self.assertEqual(self._ids(), [])
        self.assertEqual(self.logs[0][0:2], (5, "investmap_rf_registry_manual_add"))

    def test_unchanged_snapshot_message(self):
        result = self._add(status="unchanged")
        self.assertIn("снимок уже был актуален", result["message"])

    def test_not_in_list_is_rejected(self):
        with self.assertRaises(ValueError):
            self._add(global_id=999)

    def test_already_active_is_removed_from_list(self):
        result = self._add(action="already_active")

        self.assertEqual(result["action"], "already_active")
        self.assertEqual(self._ids(), [])
        self.assertEqual(self.logs, [])

    def test_api_not_found_keeps_list_and_raises_value_error(self):
        with self.assertRaises(ValueError):
            self._add(status="error", error="Внешний API не нашёл карточку.")
        self.assertEqual(self._ids(), [10])

    def test_other_api_error_raises_runtime_error(self):
        with self.assertRaises(RuntimeError):
            self._add(status="error", error="HTTP 500")
        self.assertEqual(self._ids(), [10])

    def test_empty_result_raises(self):
        with self.assertRaises(RuntimeError):
            self._add(item_none=True)

    def test_log_failure_raises_before_removal(self):
        with self.assertRaises(RuntimeError):
            self._add(log_ok=False)
        self.assertEqual(self._ids(), [10])


if __name__ == "__main__":
    unittest.main()
