# -*- coding: utf-8 -*-
"""Тесты ссылки «i» (info_url) для площадок из Инвесткарты РФ (decks).

Покрывают investmap_import.card_url, создание площадки при импорте,
сохранение ручной ссылки при обновлении версии и разовую миграцию
schema._migrate_investmap_info_url. Работают на временной in-memory
SQLite, без рабочей БД и сети.
"""
import json
import os
import sqlite3
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from decks import investmap_import as imp
from decks import library
from decks import schema
from decks.schema import ensure_schema

URL = ('https://invest.gov.ru/investment-platforms/1530953'
       '?type=investment-platform-other&details=1')


class CardUrlTest(unittest.TestCase):

    def test_url_from_global_id(self):
        self.assertEqual(imp.card_url(1530953), URL)
        self.assertEqual(imp.card_url('1530953'), URL)

    def test_bad_global_id(self):
        for bad in (None, '', 0, -5, 'abc', '12x'):
            with self.subTest(bad=bad):
                self.assertIsNone(imp.card_url(bad))


class _DbCase(unittest.TestCase):

    def setUp(self):
        self.conn = sqlite3.connect(':memory:')
        self.conn.row_factory = sqlite3.Row
        self.addCleanup(self.conn.close)
        self.conn.executescript("""
            CREATE TABLE requests (
                id INTEGER PRIMARY KEY, project_name TEXT,
                applicant_short_name TEXT, applicant_full_name TEXT,
                request_date TEXT);
            CREATE TABLE districts (id INTEGER PRIMARY KEY, name TEXT);
            CREATE TABLE users (id INTEGER PRIMARY KEY, full_name TEXT);
            CREATE TABLE investmap_rf_monitored_cards (
                global_id INTEGER PRIMARY KEY,
                is_active INTEGER NOT NULL DEFAULT 1);
            CREATE TABLE investmap_rf_card_snapshots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                global_id INTEGER NOT NULL,
                payload_json TEXT,
                fetched_at_utc TEXT);
        """)
        ensure_schema(self.conn)


class SyncInfoUrlTest(_DbCase):

    def _snapshot(self, payload, fetched='2026-12-10 09:00:00'):
        self.conn.execute(
            'INSERT INTO investmap_rf_card_snapshots '
            '(global_id, payload_json, fetched_at_utc) VALUES (?, ?, ?)',
            (payload['id'], json.dumps(payload, ensure_ascii=False), fetched))

    def _site(self, global_id):
        row = self.conn.execute(
            'SELECT id FROM site_slides WHERE source_global_id=?',
            (global_id,)).fetchone()
        return library.get_site(self.conn, row['id'])

    def _payload(self, land_area):
        return {'id': 1530953, 'siteName': 'Тестовая площадка',
                'formatSites': ['Земельный участок'], 'landArea': land_area}

    def test_created_site_gets_info_url(self):
        self.conn.execute(
            'INSERT INTO investmap_rf_monitored_cards (global_id, is_active) '
            'VALUES (1530953, 1)')
        self._snapshot(self._payload(2.5))
        report = imp.sync_from_investmap(self.conn, 1)
        self.conn.commit()
        self.assertEqual(report['created'], 1)
        self.assertEqual(report['errors'], [])
        self.assertEqual(self._site(1530953)['info_url'], URL)

    def test_update_keeps_manual_info_url(self):
        self.conn.execute(
            'INSERT INTO investmap_rf_monitored_cards (global_id, is_active) '
            'VALUES (1530953, 1)')
        self._snapshot(self._payload(2.5))
        imp.sync_from_investmap(self.conn, 1)
        self.conn.commit()
        site = self._site(1530953)
        self.conn.execute(
            'UPDATE site_slide_versions SET info_url=? WHERE id=?',
            ('https://example.org/card', site['id']))
        self.conn.commit()
        self._snapshot(self._payload(4.0), '2026-12-11 09:00:00')
        report = imp.sync_from_investmap(self.conn, 1)
        self.conn.commit()
        self.assertEqual(report['updated'], 1)
        site = self._site(1530953)
        self.assertEqual(site['area_text'], '~ 4 Га')
        self.assertEqual(site['info_url'], 'https://example.org/card')


class InfoUrlMigrationTest(_DbCase):

    def _site(self, global_id):
        return self.conn.execute(
            'INSERT INTO site_slides (source_global_id) VALUES (?)',
            (global_id,)).lastrowid

    def _version(self, site_id, version_no, info_url):
        return self.conn.execute(
            'INSERT INTO site_slide_versions '
            '(site_id, version_no, title, info_url) VALUES (?, ?, ?, ?)',
            (site_id, version_no, 'Площадка', info_url)).lastrowid

    def _url(self, version_id):
        return self.conn.execute(
            'SELECT info_url FROM site_slide_versions WHERE id=?',
            (version_id,)).fetchone()[0]

    def test_blank_urls_are_filled_and_others_kept(self):
        site = self._site(1530953)
        v_null = self._version(site, 1, None)
        v_empty = self._version(site, 2, '  ')
        v_manual = self._version(site, 3, 'https://example.org/card')
        manual_site = self._site(None)
        v_plain = self._version(manual_site, 1, None)
        changed = schema._migrate_investmap_info_url(self.conn)
        self.assertEqual(changed, 2)
        self.assertEqual(self._url(v_null), URL)
        self.assertEqual(self._url(v_empty), URL)
        self.assertEqual(self._url(v_manual), 'https://example.org/card')
        self.assertIsNone(self._url(v_plain))
        value = self.conn.execute(
            'SELECT value FROM deck_settings WHERE key=?',
            (schema._INFO_URL_FLAG,)).fetchone()[0]
        self.assertEqual(value, '2')

    def test_no_new_versions_are_created(self):
        site = self._site(1530953)
        self._version(site, 1, None)
        schema._migrate_investmap_info_url(self.conn)
        count = self.conn.execute(
            'SELECT COUNT(*) FROM site_slide_versions').fetchone()[0]
        self.assertEqual(count, 1)

    def test_second_run_changes_nothing(self):
        site = self._site(1530953)
        version_id = self._version(site, 1, None)
        schema._migrate_investmap_info_url(self.conn)
        self.conn.execute(
            'UPDATE site_slide_versions SET info_url=NULL WHERE id=?',
            (version_id,))
        self.assertEqual(schema._migrate_investmap_info_url(self.conn), 0)
        self.assertIsNone(self._url(version_id))


if __name__ == '__main__':
    unittest.main()
