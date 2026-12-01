# -*- coding: utf-8 -*-
"""Тесты decks/deck_access.py: кто может править подборку обращения."""
import os
import sqlite3
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from decks.deck_access import deck_access

EXEC, RESP, COEX, REV, OTHER = 10, 11, 12, 13, 14


class DeckAccessTest(unittest.TestCase):

    def setUp(self):
        self.conn = sqlite3.connect(':memory:')
        self.conn.row_factory = sqlite3.Row
        self.addCleanup(self.conn.close)
        self.conn.executescript("""
            CREATE TABLE requests (
                id INTEGER PRIMARY KEY, status TEXT, assigned_to INTEGER,
                responsible_id INTEGER, reviewer_id INTEGER);
            CREATE TABLE request_coexecutors (
                request_id INTEGER, user_id INTEGER);
        """)
        self.conn.execute(
            "INSERT INTO request_coexecutors VALUES (1, ?)", (COEX,))

    def _request(self, status):
        self.conn.execute("DELETE FROM requests")
        self.conn.execute(
            "INSERT INTO requests VALUES (1, ?, ?, ?, ?)",
            (status, EXEC, RESP, REV))

    def _can(self, user_id, role='employee', can_edit_others=False):
        return deck_access(self.conn, 1, user_id, role, can_edit_others)

    def test_missing_request(self):
        self.assertIsNone(deck_access(self.conn, 99, EXEC, 'employee'))

    def test_in_progress_executor_responsible_coexecutor(self):
        self._request('in_progress')
        for user in (EXEC, RESP, COEX):
            with self.subTest(user=user):
                self.assertTrue(self._can(user)['can_edit'])

    def test_in_progress_reviewer_and_stranger_cannot_edit(self):
        self._request('in_progress')
        for user in (REV, OTHER):
            with self.subTest(user=user):
                result = self._can(user)
                self.assertFalse(result['can_edit'])
                self.assertTrue(result['reason'])

    def test_under_review_only_current_reviewer(self):
        self._request('under_review')
        self.assertTrue(self._can(REV)['can_edit'])
        for user in (EXEC, RESP, COEX, OTHER):
            with self.subTest(user=user):
                result = self._can(user)
                self.assertFalse(result['can_edit'])
                self.assertIn('проверяющий', result['reason'])

    def test_no_reviewer_means_nobody_ordinary_can_edit(self):
        self._request('under_review')
        self.conn.execute("UPDATE requests SET reviewer_id=NULL")
        self.assertFalse(self._can(OTHER)['can_edit'])

    def test_privileged_roles_edit_in_both_statuses(self):
        for status in ('in_progress', 'under_review'):
            self._request(status)
            with self.subTest(status=status):
                self.assertTrue(self._can(OTHER, 'admin')['can_edit'])
                self.assertTrue(self._can(OTHER, 'manager')['can_edit'])
                self.assertTrue(self._can(OTHER, 'employee', True)['can_edit'])

    def test_other_statuses_are_read_only_for_everyone(self):
        for status in ('draft', 'registered', 'ready_to_send',
                       'sent_to_applicant', 'closed'):
            self._request(status)
            for user, role, perm in ((EXEC, 'employee', False),
                                     (OTHER, 'admin', True),
                                     (OTHER, 'manager', False)):
                with self.subTest(status=status, user=user, role=role):
                    result = self._can(user, role, perm)
                    self.assertFalse(result['can_edit'])
                    self.assertEqual(result['status'], status)
                    self.assertIn('В работе', result['reason'])


if __name__ == '__main__':
    unittest.main()
