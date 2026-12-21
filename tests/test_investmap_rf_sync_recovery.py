import sqlite3
import unittest

from services.investmap_rf_sync_recovery import (
    get_running_plan_ids_with_running_batches,
    recover_and_resume_interrupted,
)

_SCHEMA = """
CREATE TABLE investmap_rf_sync_plans (
    id INTEGER PRIMARY KEY,
    status TEXT NOT NULL,
    stop_requested INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE investmap_rf_sync_batches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    plan_id INTEGER NOT NULL,
    status TEXT NOT NULL
);
"""


class RecoverAndResumeTest(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.executescript(_SCHEMA)
        self.resumed = []

    def _plan(self, plan_id, status, stop_requested=0):
        self.conn.execute(
            "INSERT INTO investmap_rf_sync_plans VALUES (?, ?, ?)",
            (plan_id, status, stop_requested),
        )

    def _batch(self, plan_id, status="running"):
        self.conn.execute(
            "INSERT INTO investmap_rf_sync_batches (plan_id, status) VALUES (?, ?)",
            (plan_id, status),
        )

    def _recover(self, conn):
        plan_ids = sorted(
            {
                row[0]
                for row in conn.execute(
                    "SELECT plan_id FROM investmap_rf_sync_batches WHERE status = 'running'"
                )
            }
        )
        conn.execute(
            "UPDATE investmap_rf_sync_batches SET status = 'failed' WHERE status = 'running'"
        )
        for plan_id in plan_ids:
            conn.execute(
                "UPDATE investmap_rf_sync_plans SET status = 'paused' WHERE id = ?",
                (plan_id,),
            )
        return [{"plan_id": plan_id} for plan_id in plan_ids]

    def _resume(self, conn, *, plan_id):
        self.resumed.append(plan_id)

    def _run(self, **kwargs):
        return recover_and_resume_interrupted(
            self.conn, recover=self._recover, resume=kwargs.get("resume", self._resume)
        )

    def test_running_plan_with_running_batch_is_resumed(self):
        self._plan(1, "running")
        self._batch(1)

        result = self._run()

        self.assertEqual(result["recovered"], [1])
        self.assertEqual(result["resumed"], [1])
        self.assertEqual(self.resumed, [1])

    def test_paused_by_operator_is_not_resumed(self):
        self._plan(2, "paused")
        self._batch(2)

        result = self._run()

        self.assertEqual(result["recovered"], [2])
        self.assertEqual(result["resumed"], [])
        self.assertEqual(self.resumed, [])

    def test_stopping_plan_is_not_resumed(self):
        self._plan(3, "stopping", stop_requested=1)
        self._batch(3)

        result = self._run()

        self.assertEqual(result["resumed"], [])

    def test_no_running_batches_changes_nothing(self):
        self._plan(4, "running")
        self._batch(4, status="completed")

        result = self._run()

        self.assertEqual(result, {"recovered": [], "resumed": [], "errors": []})

    def test_resume_error_is_reported_not_raised(self):
        self._plan(5, "running")
        self._batch(5)

        def failing_resume(conn, *, plan_id):
            raise ValueError("нельзя")

        result = self._run(resume=failing_resume)

        self.assertEqual(result["resumed"], [])
        self.assertEqual(result["errors"], [{"plan_id": 5, "error": "нельзя"}])

    def test_selector_ignores_stop_requested_plans(self):
        self._plan(6, "running", stop_requested=1)
        self._batch(6)
        self._plan(7, "running")
        self._batch(7)

        self.assertEqual(get_running_plan_ids_with_running_batches(self.conn), [7])


if __name__ == "__main__":
    unittest.main()
