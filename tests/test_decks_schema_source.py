# -*- coding: utf-8 -*-
"""Тесты миграции колонок источника в decks/schema.py (временная SQLite-БД)."""
import os
import sqlite3
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from decks.schema import ensure_schema

# Схема первого выпуска: без колонок источника.
OLD_TABLES = """
CREATE TABLE requests (id INTEGER PRIMARY KEY);
CREATE TABLE site_slides (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    current_version_id INTEGER,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_by INTEGER,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE site_slide_versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    site_id INTEGER NOT NULL,
    version_no INTEGER NOT NULL,
    title TEXT NOT NULL,
    address TEXT,
    municipality TEXT,
    district_id INTEGER,
    area_ha REAL,
    area_text TEXT,
    site_type TEXT,
    ownership_form TEXT,
    provision_form TEXT,
    land_category TEXT,
    cadastral_numbers TEXT,
    electricity_status TEXT NOT NULL DEFAULT 'unknown',
    electricity_note TEXT,
    gas_status TEXT NOT NULL DEFAULT 'unknown',
    gas_note TEXT,
    water_status TEXT NOT NULL DEFAULT 'unknown',
    water_note TEXT,
    sewage_status TEXT NOT NULL DEFAULT 'unknown',
    sewage_note TEXT,
    functional_zoning TEXT,
    territorial_zone TEXT,
    vri TEXT,
    zouit TEXT,
    description TEXT,
    info_url TEXT,
    photo_path TEXT,
    source_note TEXT,
    change_comment TEXT,
    created_by INTEGER,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
"""


def columns(conn, table):
    return {row[1] for row in conn.execute(f'PRAGMA table_info({table})')}


class DecksSchemaSourceTest(unittest.TestCase):

    def setUp(self):
        self.conn = sqlite3.connect(':memory:')
        self.conn.row_factory = sqlite3.Row
        self.addCleanup(self.conn.close)

    def test_new_database_has_source_columns(self):
        self.conn.execute('CREATE TABLE requests (id INTEGER PRIMARY KEY)')
        ensure_schema(self.conn)
        self.assertIn('source_global_id', columns(self.conn, 'site_slides'))
        versions = columns(self.conn, 'site_slide_versions')
        self.assertIn('source', versions)
        self.assertIn('source_snapshot_id', versions)

    def test_existing_database_gets_columns_and_keeps_data(self):
        self.conn.executescript(OLD_TABLES)
        self.conn.execute("INSERT INTO site_slides (id) VALUES (1)")
        self.conn.execute(
            "INSERT INTO site_slide_versions (site_id, version_no, title) "
            "VALUES (1, 1, 'Старая площадка')")
        ensure_schema(self.conn)
        row = self.conn.execute(
            'SELECT title, source, source_snapshot_id '
            'FROM site_slide_versions').fetchone()
        self.assertEqual(row['title'], 'Старая площадка')
        self.assertEqual(row['source'], 'manual')
        self.assertIsNone(row['source_snapshot_id'])
        self.assertIsNone(self.conn.execute(
            'SELECT source_global_id FROM site_slides').fetchone()[0])

    def test_ensure_schema_is_idempotent(self):
        self.conn.executescript(OLD_TABLES)
        ensure_schema(self.conn)
        ensure_schema(self.conn)
        self.assertEqual(
            len([c for c in columns(self.conn, 'site_slides')
                 if c == 'source_global_id']), 1)

    def test_global_id_is_unique_but_null_repeats(self):
        self.conn.executescript(OLD_TABLES)
        ensure_schema(self.conn)
        self.conn.execute('INSERT INTO site_slides (source_global_id) VALUES (NULL)')
        self.conn.execute('INSERT INTO site_slides (source_global_id) VALUES (NULL)')
        self.conn.execute('INSERT INTO site_slides (source_global_id) VALUES (3222242)')
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute(
                'INSERT INTO site_slides (source_global_id) VALUES (3222242)')


if __name__ == '__main__':
    unittest.main()
