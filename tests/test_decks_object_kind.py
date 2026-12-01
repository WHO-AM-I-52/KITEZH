# -*- coding: utf-8 -*-
"""Вид объекта (участок / здание / помещение): схема, библиотека, импорт."""
import json
import os
import sqlite3
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from decks import investmap_import as imp
from decks import investmap_mapping as m
from decks import library
from decks.labels import OBJECT_KIND_LABELS
from decks.library import LibraryError
from decks.schema import ensure_schema

# Схема первого выпуска: без колонок источника и вида объекта.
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

SERVICE_TABLES = """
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
"""


def land(**extra):
    data = {'id': 1, 'siteName': 'Участок', 'formatSites': ['Земельный участок'],
            'landArea': 3.86}
    data.update(extra)
    return data


def building(**extra):
    data = {'id': 2, 'siteName': 'Здание', 'formatSites': ['Здания и сооружения'],
            'areaPropertyComplex': 18633}
    data.update(extra)
    return data


def room(**extra):
    data = {'id': 3, 'siteName': 'Помещение',
            'formatSites': ['Помещение'], 'areaPropertyComplex': 93.4}
    data.update(extra)
    return data


class ObjectKindMappingTest(unittest.TestCase):

    def test_values_from_real_cards(self):
        self.assertEqual(m.object_kind_code(land()), 'land')
        self.assertEqual(m.object_kind_code(building()), 'building')
        self.assertEqual(m.object_kind_code(room()), 'room')

    def test_case_and_spaces_do_not_matter(self):
        self.assertEqual(m.object_kind_code({'formatSites': ['  ПОМЕЩЕНИЕ ']}), 'room')
        self.assertEqual(m.object_kind_code({'formatSites': 'Здание'}), 'building')

    def test_fallback_by_area_when_format_unknown(self):
        self.assertEqual(
            m.object_kind_code({'formatSites': ['Что-то новое'],
                                'areaPropertyComplex': 50}), 'building')
        self.assertEqual(
            m.object_kind_code({'formatSites': [], 'landArea': 2}), 'land')
        self.assertEqual(m.object_kind_code({}), 'land')
        # Есть и площадь участка, и площадь объекта: формат неизвестен -> участок.
        self.assertEqual(
            m.object_kind_code({'landArea': 2, 'areaPropertyComplex': 50}), 'land')

    def test_kind_is_part_of_version_data(self):
        for payload, kind in ((land(), 'land'), (building(), 'building'),
                              (room(), 'room')):
            data = m.payload_to_version_data(payload)
            self.assertEqual(data['object_kind'], kind)
            self.assertEqual(set(data), set(library.VERSION_FIELDS))
            self.assertEqual(library.clean_version_data(data)['object_kind'], kind)


class ObjectKindLibraryTest(unittest.TestCase):

    def setUp(self):
        self.conn = sqlite3.connect(':memory:')
        self.conn.row_factory = sqlite3.Row
        self.addCleanup(self.conn.close)
        self.conn.executescript(SERVICE_TABLES)
        ensure_schema(self.conn)

    def test_labels_cover_all_kinds(self):
        self.assertEqual(set(OBJECT_KIND_LABELS), set(library.OBJECT_KINDS))
        self.assertEqual(library.DEFAULT_OBJECT_KIND, 'land')

    def test_default_is_land(self):
        site_id, _ = library.create_site(self.conn, {'title': 'Без вида'}, 1)
        self.assertEqual(library.get_site(self.conn, site_id)['object_kind'], 'land')
        for empty in (None, '', '  '):
            with self.subTest(empty=empty):
                clean = library.clean_version_data(
                    {'title': 'x', 'object_kind': empty})
                self.assertEqual(clean['object_kind'], 'land')

    def test_invalid_kind_is_rejected_without_leftovers(self):
        with self.assertRaises(LibraryError):
            library.create_site(
                self.conn, {'title': 'x', 'object_kind': 'castle'}, 1)
        self.assertEqual(self.conn.execute(
            'SELECT COUNT(*) FROM site_slides').fetchone()[0], 0)

    def test_kind_is_versioned(self):
        site_id, v1 = library.create_site(
            self.conn, {'title': 'Здание', 'object_kind': 'building'}, 1)
        v2 = library.add_version(self.conn, site_id, {'object_kind': 'room'}, 1)
        self.assertEqual(library.get_site(self.conn, site_id)['object_kind'], 'room')
        self.assertEqual(library.get_version(self.conn, v1)['object_kind'], 'building')
        library.add_version(self.conn, site_id, {'title': 'Новое'}, 1)
        self.assertEqual(library.get_site(self.conn, site_id)['object_kind'], 'room')
        self.assertIsNotNone(library.get_version(self.conn, v2))


class ObjectKindSchemaTest(unittest.TestCase):

    def setUp(self):
        self.conn = sqlite3.connect(':memory:')
        self.conn.row_factory = sqlite3.Row
        self.addCleanup(self.conn.close)

    def test_new_database_has_column(self):
        self.conn.execute('CREATE TABLE requests (id INTEGER PRIMARY KEY)')
        ensure_schema(self.conn)
        names = {r[1] for r in self.conn.execute(
            'PRAGMA table_info(site_slide_versions)')}
        self.assertIn('object_kind', names)

    def test_existing_database_gets_default_land(self):
        self.conn.executescript(OLD_TABLES)
        self.conn.execute('INSERT INTO site_slides (id) VALUES (1)')
        self.conn.execute(
            "INSERT INTO site_slide_versions (site_id, version_no, title) "
            "VALUES (1, 1, 'Старая')")
        ensure_schema(self.conn)
        ensure_schema(self.conn)
        row = self.conn.execute(
            'SELECT title, object_kind FROM site_slide_versions').fetchone()
        self.assertEqual((row['title'], row['object_kind']), ('Старая', 'land'))


class ObjectKindImportTest(unittest.TestCase):

    def setUp(self):
        self.conn = sqlite3.connect(':memory:')
        self.conn.row_factory = sqlite3.Row
        self.addCleanup(self.conn.close)
        self.conn.executescript(SERVICE_TABLES)
        ensure_schema(self.conn)

    def _snapshot(self, payload):
        global_id = payload['id']
        self.conn.execute(
            'INSERT OR IGNORE INTO investmap_rf_monitored_cards (global_id) '
            'VALUES (?)', (global_id,))
        self.conn.execute(
            'INSERT INTO investmap_rf_card_snapshots '
            '(global_id, payload_json, fetched_at_utc) VALUES (?, ?, ?)',
            (global_id, json.dumps(payload), '2026-12-01T08:00:00+00:00'))

    def _kind(self, global_id):
        row = self.conn.execute(
            'SELECT v.object_kind AS kind FROM site_slides s '
            'JOIN site_slide_versions v ON v.id = s.current_version_id '
            'WHERE s.source_global_id=?', (global_id,)).fetchone()
        return row['kind']

    def test_import_sets_kind_for_each_card(self):
        for payload in (land(), building(), room()):
            self._snapshot(payload)
        report = imp.sync_from_investmap(self.conn, 1)
        self.assertEqual(report['created'], 3)
        self.assertEqual(report['errors'], [])
        self.assertEqual(
            (self._kind(1), self._kind(2), self._kind(3)),
            ('land', 'building', 'room'))

    def test_old_building_saved_as_land_is_fixed_by_next_import(self):
        self._snapshot(building())
        imp.sync_from_investmap(self.conn, 1)
        # Как до появления вида объекта: версия создана со значением по умолчанию.
        self.conn.execute("UPDATE site_slide_versions SET object_kind='land'")
        self.assertEqual(self._kind(2), 'land')
        report = imp.sync_from_investmap(self.conn, 1)
        self.assertEqual(report['updated'], 1)
        self.assertEqual(self._kind(2), 'building')
        report = imp.sync_from_investmap(self.conn, 1)
        self.assertEqual(report['unchanged'], 1)

    def test_manual_choice_of_kind_is_protected(self):
        self._snapshot(building())
        imp.sync_from_investmap(self.conn, 1)
        site_id = self.conn.execute(
            'SELECT id FROM site_slides').fetchone()['id']
        library.add_version(self.conn, site_id, {'object_kind': 'room'}, 5)
        self._snapshot(building(siteName='Новое имя'))
        report = imp.sync_from_investmap(self.conn, 1)
        self.assertEqual(report['changed_in_api_manual'], 1)
        self.assertEqual(self._kind(2), 'room')


if __name__ == '__main__':
    unittest.main()
