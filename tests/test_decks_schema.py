# -*- coding: utf-8 -*-
"""Тесты схемы модуля decks (подборки площадок).

Работают на временной SQLite-БД через реальную последовательность
миграций приложения, без production-приложения и без рабочей БД.
Каскадное удаление проверяется при PRAGMA foreign_keys = OFF и ON.
"""
import os
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import db as db_module
import migrations as migrations_module
from decks.schema import ensure_schema

_TABLES = {
    'site_slides', 'site_slide_versions', 'request_decks',
    'deck_slides', 'deck_settings',
}
_TRIGGERS = {'trg_decks_request_delete', 'trg_decks_deck_delete'}


class DecksSchemaTest(unittest.TestCase):

    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmpdir.cleanup)
        self.db_path = os.path.join(self._tmpdir.name, 'test.db')

        self.addCleanup(setattr, db_module, 'DB_PATH', db_module.DB_PATH)
        self.addCleanup(setattr, migrations_module, 'DB_PATH',
                        migrations_module.DB_PATH)
        self.addCleanup(setattr, db_module, '_migrated', db_module._migrated)

        db_module.DB_PATH = self.db_path
        migrations_module.DB_PATH = self.db_path
        db_module._migrated = False
        # Реальная последовательность запуска приложения (app.py).
        migrations_module.init_db()
        migrations_module.migrate_db()
        migrations_module.migrate_districts()
        db_module.run_migrations()

        conn = sqlite3.connect(self.db_path)
        try:
            ensure_schema(conn)
            conn.commit()
        finally:
            conn.close()

    def _conn(self, foreign_keys=True):
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute('PRAGMA foreign_keys=%s' % ('ON' if foreign_keys else 'OFF'))
        return conn

    def _names(self, conn, kind):
        rows = conn.execute(
            'SELECT name FROM sqlite_master WHERE type = ?', (kind,)).fetchall()
        return {r[0] for r in rows}

    def _seed(self, conn):
        """Заявка, площадка с версией, подборка и один слайд."""
        conn.execute(
            "INSERT INTO requests (applicant_short_name) VALUES ('Тест')")
        req_id = conn.execute('SELECT last_insert_rowid()').fetchone()[0]
        conn.execute('INSERT INTO site_slides DEFAULT VALUES')
        site_id = conn.execute('SELECT last_insert_rowid()').fetchone()[0]
        conn.execute(
            'INSERT INTO site_slide_versions (site_id, version_no, title) '
            "VALUES (?, 1, 'Площадка')", (site_id,))
        ver_id = conn.execute('SELECT last_insert_rowid()').fetchone()[0]
        conn.execute('INSERT INTO request_decks (request_id) VALUES (?)',
                     (req_id,))
        deck_id = conn.execute('SELECT last_insert_rowid()').fetchone()[0]
        conn.execute(
            'INSERT INTO deck_slides (deck_id, site_id, version_id) '
            'VALUES (?, ?, ?)', (deck_id, site_id, ver_id))
        conn.commit()
        return {'req': req_id, 'site': site_id, 'ver': ver_id, 'deck': deck_id}

    def _count(self, conn, table):
        return conn.execute('SELECT COUNT(*) FROM %s' % table).fetchone()[0]

    def test_tables_and_triggers_created(self):
        conn = self._conn()
        try:
            self.assertTrue(_TABLES <= self._names(conn, 'table'))
            self.assertTrue(_TRIGGERS <= self._names(conn, 'trigger'))
        finally:
            conn.close()

    def test_default_settings_seeded(self):
        conn = self._conn()
        try:
            rows = dict(conn.execute(
                'SELECT key, value FROM deck_settings').fetchall())
        finally:
            conn.close()
        for key in ('title_heading', 'title_region', 'contacts_phone',
                    'contacts_email', 'contacts_site'):
            self.assertTrue(rows.get(key), key)

    def test_ensure_schema_is_idempotent(self):
        conn = self._conn()
        try:
            conn.execute(
                "UPDATE deck_settings SET value = 'custom' "
                "WHERE key = 'contacts_phone'")
            conn.commit()
            before = self._count(conn, 'deck_settings')
            ensure_schema(conn)
            conn.commit()
            self.assertEqual(self._count(conn, 'deck_settings'), before)
            # Изменённое значение не затирается повторной инициализацией.
            value = conn.execute(
                "SELECT value FROM deck_settings WHERE key = 'contacts_phone'"
            ).fetchone()[0]
            self.assertEqual(value, 'custom')
        finally:
            conn.close()

    def test_version_defaults(self):
        conn = self._conn()
        try:
            ids = self._seed(conn)
            row = conn.execute(
                'SELECT * FROM site_slide_versions WHERE id = ?',
                (ids['ver'],)).fetchone()
            for col in ('electricity_status', 'gas_status',
                        'water_status', 'sewage_status'):
                self.assertEqual(row[col], 'unknown', col)
        finally:
            conn.close()

    def test_version_number_unique_per_site(self):
        conn = self._conn()
        try:
            ids = self._seed(conn)
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(
                    'INSERT INTO site_slide_versions '
                    '(site_id, version_no, title) VALUES (?, 1, ?)',
                    (ids['site'], 'Дубль'))
        finally:
            conn.close()

    def test_site_not_repeated_in_deck(self):
        conn = self._conn()
        try:
            ids = self._seed(conn)
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(
                    'INSERT INTO deck_slides (deck_id, site_id, version_id) '
                    'VALUES (?, ?, ?)', (ids['deck'], ids['site'], ids['ver']))
        finally:
            conn.close()

    def test_one_deck_per_request(self):
        conn = self._conn()
        try:
            ids = self._seed(conn)
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(
                    'INSERT INTO request_decks (request_id) VALUES (?)',
                    (ids['req'],))
        finally:
            conn.close()

    def test_delete_request_removes_deck_and_slides(self):
        for foreign_keys in (False, True):
            with self.subTest(foreign_keys=foreign_keys):
                conn = self._conn(foreign_keys)
                try:
                    ids = self._seed(conn)
                    conn.execute('DELETE FROM requests WHERE id = ?',
                                 (ids['req'],))
                    conn.commit()
                    left = conn.execute(
                        'SELECT COUNT(*) FROM request_decks WHERE id = ?',
                        (ids['deck'],)).fetchone()[0]
                    self.assertEqual(left, 0)
                    left = conn.execute(
                        'SELECT COUNT(*) FROM deck_slides WHERE deck_id = ?',
                        (ids['deck'],)).fetchone()[0]
                    self.assertEqual(left, 0)
                    # Площадка и её версия остаются в библиотеке.
                    left = conn.execute(
                        'SELECT COUNT(*) FROM site_slide_versions '
                        'WHERE id = ?', (ids['ver'],)).fetchone()[0]
                    self.assertEqual(left, 1)
                finally:
                    conn.close()


if __name__ == '__main__':
    unittest.main()
