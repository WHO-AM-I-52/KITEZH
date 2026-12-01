# -*- coding: utf-8 -*-
"""Тесты decks/investmap_import.py на временной SQLite-БД (без сети и без API)."""
import json
import os
import sqlite3
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from decks import investmap_import as imp
from decks import library
from decks.schema import ensure_schema

PAYLOAD = {
    'id': 1521049,
    'siteName': 'Земельный участок, площадью 3,86 га в р.п. Ардатов',
    'adressObject': 'р.п. Ардатов, улица Советская, 16',
    'municipality': 'Ардатовский муниципальный округ',
    'typeSites': ['Браунфилд'],
    'formOwnerships': ['Региональная'],
    'transactionForms': ['Аренда', 'Продажа'],
    'landArea': 3.86,
    'landCategory': ['Земли населенных пунктов'],
    'cadastralLandNumber': '52:51:0070003:238',
    'nameOwner': 'Не переносится',
    'powerSupply': {'availability': 'Возможно подключение'},
    'gasSupply': {'availability': 'Возможно подключение'},
    'waterSupply': {'availability': 'Возможно подключение'},
    'waterDisposal': {'availability': 'Нет'},
}


def payload(**changes):
    data = json.loads(json.dumps(PAYLOAD))
    data.update(changes)
    return data


class InvestmapImportTest(unittest.TestCase):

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

    def _card(self, global_id=1521049, active=1, snapshot=None,
              fetched='2026-12-01T08:00:00+00:00'):
        self.conn.execute(
            'INSERT OR REPLACE INTO investmap_rf_monitored_cards '
            '(global_id, is_active) VALUES (?, ?)', (global_id, active))
        if snapshot is not None:
            text = snapshot if isinstance(snapshot, str) else json.dumps(snapshot)
            self.conn.execute(
                'INSERT INTO investmap_rf_card_snapshots '
                '(global_id, payload_json, fetched_at_utc) VALUES (?, ?, ?)',
                (global_id, text, fetched))

    def _site(self, global_id=1521049):
        return self.conn.execute(
            'SELECT * FROM site_slides WHERE source_global_id=?',
            (global_id,)).fetchone()

    def _versions(self, site_id):
        return self.conn.execute(
            'SELECT * FROM site_slide_versions WHERE site_id=? '
            'ORDER BY version_no', (site_id,)).fetchall()

    def test_creates_site_from_active_card(self):
        self._card(snapshot=PAYLOAD)
        report = imp.sync_from_investmap(self.conn, user_id=7)
        self.assertEqual(report['created'], 1)
        self.assertEqual(report['errors'], [])
        site = self._site()
        self.assertEqual(site['is_active'], 1)
        version = self._versions(site['id'])[0]
        self.assertEqual(version['source'], 'investmap')
        self.assertIsNotNone(version['source_snapshot_id'])
        self.assertEqual(version['created_by'], 7)
        self.assertEqual(version['change_comment'], imp.COMMENT_CREATE)
        current = library.get_site(self.conn, site['id'])
        self.assertEqual(current['title'], PAYLOAD['siteName'])
        self.assertEqual(current['area_text'], '~ 3,86 Га')
        self.assertEqual(current['water_status'], 'possible')
        self.assertEqual(current['sewage_status'], 'none')
        self.assertIn('снимок от 01.12.2026', current['source_note'])

    def test_second_run_changes_nothing(self):
        self._card(snapshot=PAYLOAD)
        imp.sync_from_investmap(self.conn, 1)
        report = imp.sync_from_investmap(self.conn, 1)
        self.assertEqual(report['created'], 0)
        self.assertEqual(report['unchanged'], 1)
        self.assertEqual(len(self._versions(self._site()['id'])), 1)

    def test_new_snapshot_makes_new_version_for_untouched_site(self):
        self._card(snapshot=PAYLOAD)
        imp.sync_from_investmap(self.conn, 1)
        self._card(snapshot=payload(
            gasSupply={'availability': 'Да', 'freePower': 5.5}))
        report = imp.sync_from_investmap(self.conn, 1)
        self.assertEqual(report['updated'], 1)
        site = self._site()
        versions = self._versions(site['id'])
        self.assertEqual([v['version_no'] for v in versions], [1, 2])
        self.assertEqual(versions[1]['source'], 'investmap')
        self.assertEqual(versions[1]['change_comment'], imp.COMMENT_UPDATE)
        current = library.get_site(self.conn, site['id'])
        self.assertEqual(current['id'], versions[1]['id'])
        self.assertEqual(current['gas_status'], 'available')
        self.assertEqual(current['gas_note'], 'Свободно 5,5 куб. м/ч')

    def test_manual_edit_is_protected(self):
        self._card(snapshot=PAYLOAD)
        imp.sync_from_investmap(self.conn, 1)
        site_id = self._site()['id']
        library.add_version(self.conn, site_id, {'title': 'Моё название'}, 5)
        self._card(snapshot=payload(waterSupply={'availability': 'Да'}))
        report = imp.sync_from_investmap(self.conn, 1)
        self.assertEqual(report['changed_in_api_manual'], 1)
        self.assertEqual(report['updated'], 0)
        self.assertEqual(len(self._versions(site_id)), 2)
        self.assertEqual(
            library.get_site(self.conn, site_id)['title'], 'Моё название')

    def test_update_keeps_fields_not_imported(self):
        self._card(snapshot=PAYLOAD)
        imp.sync_from_investmap(self.conn, 1)
        site_id = self._site()['id']
        # Поля, которых нет в API, редактирует человек только через версию
        # source='manual'; здесь эмулируем версию, помеченную как импорт.
        v = library.add_version(
            self.conn, site_id, {'photo_path': 'a' * 32 + '.jpg'}, 1)
        self.conn.execute(
            "UPDATE site_slide_versions SET source='investmap' WHERE id=?", (v,))
        self._card(snapshot=payload(gasSupply={'availability': 'Да'}))
        report = imp.sync_from_investmap(self.conn, 1)
        self.assertEqual(report['updated'], 1)
        self.assertEqual(
            library.get_site(self.conn, site_id)['photo_path'],
            'a' * 32 + '.jpg')

    def test_deactivated_card_deactivates_site(self):
        self._card(snapshot=PAYLOAD)
        imp.sync_from_investmap(self.conn, 1)
        self.conn.execute(
            'UPDATE investmap_rf_monitored_cards SET is_active=0')
        report = imp.sync_from_investmap(self.conn, 1)
        self.assertEqual(report['deactivated'], 1)
        self.assertEqual(self._site()['is_active'], 0)
        self.assertEqual(len(self._versions(self._site()['id'])), 1)
        report = imp.sync_from_investmap(self.conn, 1)
        self.assertEqual(report['deactivated'], 0)

    def test_inactive_card_without_site_is_not_imported(self):
        self._card(active=0, snapshot=PAYLOAD)
        report = imp.sync_from_investmap(self.conn, 1)
        self.assertEqual(report['created'], 0)
        self.assertIsNone(self._site())

    def test_card_without_snapshot(self):
        self._card()
        report = imp.sync_from_investmap(self.conn, 1)
        self.assertEqual(report['no_snapshot'], 1)
        self.assertIsNone(self._site())

    def test_site_inactive_in_library_is_not_reactivated(self):
        self._card(snapshot=PAYLOAD)
        imp.sync_from_investmap(self.conn, 1)
        library.set_active(self.conn, self._site()['id'], False)
        report = imp.sync_from_investmap(self.conn, 1)
        self.assertEqual(report['inactive_in_library'], 1)
        self.assertEqual(self._site()['is_active'], 0)

    def test_bad_snapshot_does_not_stop_import(self):
        self._card(global_id=1, snapshot='{не json')
        self._card(global_id=2, snapshot=payload(id=2))
        report = imp.sync_from_investmap(self.conn, 1)
        self.assertEqual(report['created'], 1)
        self.assertEqual(len(report['errors']), 1)
        self.assertEqual(report['errors'][0][0], 1)
        self.assertIsNone(self._site(1))
        self.assertIsNotNone(self._site(2))

    def test_latest_snapshot_is_used(self):
        self._card(snapshot=payload(siteName='Старое название'))
        self._card(snapshot=payload(siteName='Новое название'))
        imp.sync_from_investmap(self.conn, 1)
        self.assertEqual(
            library.get_site(self.conn, self._site()['id'])['title'],
            'Новое название')

    def test_personal_data_not_stored(self):
        self._card(snapshot=PAYLOAD)
        imp.sync_from_investmap(self.conn, 1)
        dump = ' '.join(
            str(v) for row in self.conn.execute(
                'SELECT * FROM site_slide_versions') for v in tuple(row))
        self.assertNotIn('Не переносится', dump)


if __name__ == '__main__':
    unittest.main()
