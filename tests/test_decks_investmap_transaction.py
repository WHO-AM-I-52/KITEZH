# -*- coding: utf-8 -*-
"""Транзакционность decks/investmap_import.py: весь импорт — одна транзакция."""
import json
import os
import sqlite3
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from decks import investmap_import as imp
from decks.schema import ensure_schema


class InvestmapImportTransactionTest(unittest.TestCase):

    def setUp(self):
        self.conn = sqlite3.connect(':memory:')
        self.conn.row_factory = sqlite3.Row
        self.addCleanup(self.conn.close)
        self.conn.executescript("""
            CREATE TABLE requests (id INTEGER PRIMARY KEY);
            CREATE TABLE districts (id INTEGER PRIMARY KEY, name TEXT);
            CREATE TABLE users (id INTEGER PRIMARY KEY, full_name TEXT);
            CREATE TABLE investmap_rf_monitored_cards (
                global_id INTEGER PRIMARY KEY,
                is_active INTEGER NOT NULL DEFAULT 1);
            CREATE TABLE investmap_rf_card_snapshots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                global_id INTEGER NOT NULL,
                payload_json TEXT NOT NULL,
                fetched_at_utc TEXT NOT NULL);
        """)
        ensure_schema(self.conn)
        for global_id, payload in ((1, {'id': 1, 'siteName': 'Первая'}),
                                   (2, '{не json'),
                                   (3, {'id': 3, 'siteName': 'Третья'})):
            text = payload if isinstance(payload, str) else json.dumps(payload)
            self.conn.execute(
                'INSERT INTO investmap_rf_monitored_cards (global_id) VALUES (?)',
                (global_id,))
            self.conn.execute(
                'INSERT INTO investmap_rf_card_snapshots '
                '(global_id, payload_json, fetched_at_utc) VALUES (?, ?, ?)',
                (global_id, text, '2026-12-01T08:00:00+00:00'))
        self.conn.commit()

    def _sites(self):
        return self.conn.execute('SELECT COUNT(*) FROM site_slides').fetchone()[0]

    def test_rollback_reverts_whole_import(self):
        report = imp.sync_from_investmap(self.conn, 1)
        self.assertEqual(report['created'], 2)
        self.assertEqual(len(report['errors']), 1)
        self.assertEqual(self._sites(), 2)
        self.conn.rollback()
        self.assertEqual(self._sites(), 0)
        self.assertEqual(self.conn.execute(
            'SELECT COUNT(*) FROM site_slide_versions').fetchone()[0], 0)

    def test_commit_keeps_import(self):
        imp.sync_from_investmap(self.conn, 1)
        self.conn.commit()
        self.conn.rollback()
        self.assertEqual(self._sites(), 2)

    def test_works_inside_open_transaction(self):
        self.conn.execute('BEGIN')
        report = imp.sync_from_investmap(self.conn, 1)
        self.assertEqual(report['created'], 2)
        self.conn.rollback()
        self.assertEqual(self._sites(), 0)


if __name__ == '__main__':
    unittest.main()
