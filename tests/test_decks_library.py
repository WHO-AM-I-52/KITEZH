# -*- coding: utf-8 -*-
"""Тесты сервиса библиотеки площадок (decks/library.py).

Работают на временной SQLite-БД через реальную последовательность
миграций приложения, без production-приложения и без рабочей БД.
"""
import os
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import db as db_module
import migrations as migrations_module
from decks import library
from decks.library import LibraryError
from decks.schema import ensure_schema


class DecksLibraryTest(unittest.TestCase):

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
        migrations_module.init_db()
        migrations_module.migrate_db()
        migrations_module.migrate_districts()
        db_module.run_migrations()

        self.conn = sqlite3.connect(self.db_path)
        self.conn.row_factory = sqlite3.Row
        self.addCleanup(self.conn.close)
        ensure_schema(self.conn)
        self.conn.commit()

        rows = self.conn.execute(
            'SELECT id FROM districts ORDER BY id LIMIT 2').fetchall()
        if len(rows) < 2:
            self.skipTest('В справочнике нет двух районов')
        self.d1, self.d2 = rows[0][0], rows[1][0]

    def _make(self, title='Площадка Южная', **extra):
        data = {'title': title}
        data.update(extra)
        return library.create_site(self.conn, data, user_id=1)

    def _count(self, table):
        return self.conn.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0]

    def test_create_site_makes_version_one_current(self):
        site_id, version_id = self._make(area_ha='12,5', district_id=self.d1)
        site = library.get_site(self.conn, site_id)
        self.assertEqual(site['id'], version_id)
        self.assertEqual(site['version_no'], 1)
        self.assertEqual(site['title'], 'Площадка Южная')
        self.assertEqual(site['area_ha'], 12.5)
        self.assertEqual(site['electricity_status'], 'unknown')
        self.assertEqual(site['is_active'], 1)

    def test_add_version_merges_changes_and_becomes_current(self):
        site_id, v1 = self._make(area_ha=10, address='г. Богородск',
                                 electricity_status='available')
        v2 = library.add_version(self.conn, site_id, {'area_ha': '15'},
                                 user_id=1, comment='расширили')
        site = library.get_site(self.conn, site_id)
        self.assertEqual(site['id'], v2)
        self.assertEqual(site['version_no'], 2)
        self.assertEqual(site['area_ha'], 15.0)
        self.assertEqual(site['address'], 'г. Богородск')
        self.assertEqual(site['electricity_status'], 'available')
        self.assertEqual(site['change_comment'], 'расширили')
        self.assertEqual(library.get_version(self.conn, v1)['area_ha'], 10.0)

    def test_rollback_to_previous_version(self):
        site_id, v1 = self._make(area_ha=10)
        v2 = library.add_version(self.conn, site_id, {'area_ha': 20}, 1)
        library.set_current_version(self.conn, site_id, v1)
        self.assertEqual(library.get_site(self.conn, site_id)['area_ha'], 10.0)
        versions = library.list_versions(self.conn, site_id)
        self.assertEqual([v['version_no'] for v in versions], [2, 1])
        self.assertEqual([bool(v['is_current']) for v in versions],
                         [False, True])
        self.assertEqual(self._count('site_slide_versions'), 2)
        self.assertIsNotNone(library.get_version(self.conn, v2))

    def test_add_version_without_make_current_keeps_current(self):
        site_id, v1 = self._make(area_ha=10)
        library.add_version(self.conn, site_id, {'area_ha': 20}, 1,
                            make_current=False)
        self.assertEqual(library.get_site(self.conn, site_id)['id'], v1)

    def test_set_current_version_rejects_foreign_version(self):
        site1, _ = self._make('Первая')
        _, other_version = self._make('Вторая')
        with self.assertRaises(LibraryError):
            library.set_current_version(self.conn, site1, other_version)

    def test_add_version_unknown_site(self):
        with self.assertRaises(LibraryError):
            library.add_version(self.conn, 9999, {'title': 'x'}, 1)

    def test_validation_errors(self):
        for bad in ({'title': '  '},
                    {'title': 'x', 'area_ha': 'abc'},
                    {'title': 'x', 'district_id': 'abc'},
                    {'title': 'x', 'gas_status': 'maybe'}):
            with self.subTest(bad=bad):
                with self.assertRaises(LibraryError):
                    library.create_site(self.conn, bad, user_id=1)
        # Некорректные данные не оставляют «пустой» площадки.
        self.assertEqual(self._count('site_slides'), 0)
        self.assertEqual(self._count('site_slide_versions'), 0)

    def test_filters(self):
        a, _ = self._make('Площадка Южная', area_ha=12.5,
                          district_id=self.d1, site_type='greenfield',
                          electricity_status='available',
                          address='г. Богородск')
        b, _ = self._make('ПЛОЩАДКА Северная', area_ha=3,
                          district_id=self.d2, site_type='brownfield',
                          gas_status='planned')

        def ids(filters):
            return {r['site_id'] for r in library.list_sites(self.conn, filters)}

        self.assertEqual(ids({}), {a, b})
        self.assertEqual(ids({'q': 'северная'}), {b})
        self.assertEqual(ids({'q': 'БОГОРОДСК'}), {a})
        self.assertEqual(ids({'area_min': '10'}), {a})
        self.assertEqual(ids({'area_max': '5'}), {b})
        self.assertEqual(ids({'area_min': 3, 'area_max': 12.5}), {a, b})
        self.assertEqual(ids({'district_id': str(self.d2)}), {b})
        self.assertEqual(ids({'site_type': 'greenfield'}), {a})
        self.assertEqual(ids({'electricity': 'available'}), {a})
        self.assertEqual(ids({'gas': 'planned'}), {b})
        self.assertEqual(ids({'q': 'площадка', 'area_min': 10}), {a})

    def test_engineering_statuses_and_labels(self):
        labels = library.ENGINEERING_STATUS_LABELS
        self.assertEqual(set(labels),
                         {'unknown', 'available', 'possible', 'planned', 'none'})
        self.assertEqual(labels['unknown'], 'Требуется уточнение')
        self.assertEqual(labels['planned'], 'Получены ТУ')
        self.assertEqual(labels['possible'], 'Возможно подключение')
        site_id, _ = self._make(water_status='possible',
                                water_note='до 50 м3/сутки')
        site = library.get_site(self.conn, site_id)
        self.assertEqual(site['water_status'], 'possible')
        self.assertEqual(site['water_note'], 'до 50 м3/сутки')
        found = library.list_sites(self.conn, {'water': 'possible'})
        self.assertEqual([r['site_id'] for r in found], [site_id])

    def test_deactivate_hides_site_but_keeps_versions(self):
        site_id, _ = self._make()
        library.set_active(self.conn, site_id, False)
        self.assertEqual(library.list_sites(self.conn), [])
        shown = library.list_sites(self.conn, include_inactive=True)
        self.assertEqual([r['site_id'] for r in shown], [site_id])
        self.assertEqual(shown[0]['is_active'], 0)
        library.set_active(self.conn, site_id, True)
        self.assertEqual(len(library.list_sites(self.conn)), 1)
        self.assertEqual(self._count('site_slide_versions'), 1)

    def test_version_label_uses_moscow_date(self):
        site_id, version_id = self._make()
        for created, expected in (
                ('2026-11-30 10:00:00', '30.11.2026'),
                ('2026-11-30 22:30:00', '01.12.2026')):
            with self.subTest(created=created):
                self.conn.execute(
                    'UPDATE site_slide_versions SET created_at=? WHERE id=?',
                    (created, version_id))
                label = library.version_label(
                    library.get_version(self.conn, version_id))
                self.assertEqual(label, f'Площадка №{site_id} от {expected}')


if __name__ == '__main__':
    unittest.main()
