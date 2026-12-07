# -*- coding: utf-8 -*-
"""Тесты знака «~» перед числом в площади (decks).

Покрывают library (normalize_area_text, clean_version_data, add_version),
правку слайда в подборке (deck_service.update_slide), разовую миграцию
старых записей (schema._migrate_area_tilde) и переносы строк в PPTX.
Работают на временной in-memory SQLite, без рабочей БД.
"""
import io
import json
import os
import sqlite3
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from decks import deck_service as ds
from decks import library
from decks import schema
from decks.schema import ensure_schema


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
        """)
        ensure_schema(self.conn)


class LibraryAreaTextTest(_DbCase):

    def test_normalize_area_text(self):
        cases = [
            ('3,86 Га', '~ 3,86 Га'),
            ('~ 3,86 Га', '~ 3,86 Га'),
            ('~3,86 Га', '~ 3,86 Га'),
            ('  3,86 Га ', '~ 3,86 Га'),
            ('16 000 кв. м', '~ 16 000 кв. м'),
            ('по запросу', 'по запросу'),
            ('', None),
            ('   ', None),
            (None, None),
        ]
        for raw, expected in cases:
            with self.subTest(raw=raw):
                self.assertEqual(library.normalize_area_text(raw), expected)
                if expected:
                    self.assertEqual(
                        library.normalize_area_text(expected), expected)

    def test_parse_area_ha(self):
        self.assertEqual(library.parse_area_ha('~ 3,86 Га'), 3.86)
        self.assertEqual(library.parse_area_ha('~ 1 234,5 Га'), 1234.5)
        self.assertIsNone(library.parse_area_ha('~ 16 000 кв. м'))
        self.assertIsNone(library.parse_area_ha(None))

    def test_clean_version_data_from_text(self):
        out = library.clean_version_data(
            {'title': 'Площадка', 'area_text': '3,86 Га'})
        self.assertEqual(out['area_text'], '~ 3,86 Га')
        self.assertEqual(out['area_ha'], 3.86)

    def test_clean_version_data_from_area_ha_only(self):
        out = library.clean_version_data(
            {'title': 'Площадка', 'area_ha': '12,5'})
        self.assertEqual(out['area_text'], '~ 12,5 Га')
        self.assertEqual(out['area_ha'], 12.5)

    def test_clean_version_data_square_meters(self):
        out = library.clean_version_data(
            {'title': 'Площадка', 'area_text': '16 000 кв. м'})
        self.assertEqual(out['area_text'], '~ 16 000 кв. м')
        self.assertIsNone(out['area_ha'])

    def test_create_site_stores_tilde(self):
        site_id, _ = library.create_site(
            self.conn, {'title': 'Площадка', 'area_text': '3,86 Га'}, 1)
        site = library.get_site(self.conn, site_id)
        self.assertEqual(site['area_text'], '~ 3,86 Га')
        self.assertEqual(site['area_ha'], 3.86)

    def test_add_version_with_only_area_ha_rebuilds_text(self):
        site_id, _ = library.create_site(
            self.conn, {'title': 'Площадка', 'area_text': '3,86 Га'}, 1)
        library.add_version(self.conn, site_id, {'area_ha': 10}, 1)
        site = library.get_site(self.conn, site_id)
        self.assertEqual(site['area_ha'], 10.0)
        self.assertEqual(site['area_text'], '~ 10 Га')

    def test_add_version_with_area_text_updates_area_ha(self):
        site_id, _ = library.create_site(
            self.conn, {'title': 'Площадка', 'area_text': '3,86 Га'}, 1)
        library.add_version(self.conn, site_id, {'area_text': '5 Га'}, 1)
        site = library.get_site(self.conn, site_id)
        self.assertEqual(site['area_text'], '~ 5 Га')
        self.assertEqual(site['area_ha'], 5.0)


class DeckSlideAreaTextTest(_DbCase):

    def setUp(self):
        super().setUp()
        self.conn.execute(
            "INSERT INTO requests (id, project_name) VALUES (1, 'Проект')")
        self.deck = ds.ensure_deck(self.conn, 1, user_id=7)

    def _slide(self, area_text='3,86 Га'):
        site_id, _ = library.create_site(
            self.conn, {'title': 'Площадка', 'area_text': area_text}, 1)
        return ds.add_site(self.conn, self.deck['id'], site_id, 7)

    def _view(self, slide_id):
        return [s for s in ds.list_slides(self.conn, self.deck['id'])
                if s['id'] == slide_id][0]

    def test_edit_adds_tilde(self):
        slide_id = self._slide()
        ds.update_slide(self.conn, slide_id, {'area_text': '5 Га'})
        view = self._view(slide_id)
        self.assertEqual(view['overrides'], {'area_text': '~ 5 Га'})
        self.assertEqual(view['data']['area_text'], '~ 5 Га')
        self.assertEqual(view['base']['area_text'], '~ 3,86 Га')

    def test_same_value_without_tilde_is_not_an_override(self):
        slide_id = self._slide()
        ds.update_slide(self.conn, slide_id, {'area_text': '3,86 Га'})
        view = self._view(slide_id)
        self.assertEqual(view['overrides'], {})
        self.assertFalse(view['is_modified'])

    def test_value_with_tilde_is_kept(self):
        slide_id = self._slide()
        ds.update_slide(self.conn, slide_id, {'area_text': '~ 4 Га'})
        self.assertEqual(self._view(slide_id)['data']['area_text'], '~ 4 Га')

    def test_clearing_is_still_an_override(self):
        slide_id = self._slide()
        ds.update_slide(self.conn, slide_id, {'area_text': ''})
        view = self._view(slide_id)
        self.assertEqual(view['overrides'], {'area_text': None})
        self.assertIsNone(view['data']['area_text'])

    def test_text_without_digits_is_unchanged(self):
        slide_id = self._slide()
        ds.update_slide(self.conn, slide_id, {'area_text': 'по запросу'})
        self.assertEqual(
            self._view(slide_id)['data']['area_text'], 'по запросу')


class AreaTildeMigrationTest(_DbCase):

    def _raw_version(self, area_text, area_ha=None):
        site_id = self.conn.execute(
            'INSERT INTO site_slides DEFAULT VALUES').lastrowid
        version_id = self.conn.execute(
            'INSERT INTO site_slide_versions '
            '(site_id, version_no, title, area_text, area_ha) '
            "VALUES (?, 1, 'Площадка', ?, ?)",
            (site_id, area_text, area_ha)).lastrowid
        self.conn.execute(
            'UPDATE site_slides SET current_version_id=? WHERE id=?',
            (version_id, site_id))
        return site_id, version_id

    def _area_text(self, version_id):
        return self.conn.execute(
            'SELECT area_text FROM site_slide_versions WHERE id=?',
            (version_id,)).fetchone()[0]

    def _raw_slide(self, site_id, version_id, data):
        deck_id = self.conn.execute(
            "SELECT id FROM request_decks WHERE request_id=1").fetchone()
        if deck_id is None:
            self.conn.execute(
                "INSERT INTO requests (id, project_name) VALUES (1, 'Проект')")
            deck_id = self.conn.execute(
                'INSERT INTO request_decks (request_id) VALUES (1)').lastrowid
        else:
            deck_id = deck_id[0]
        return self.conn.execute(
            'INSERT INTO deck_slides (deck_id, site_id, version_id, '
            'data_json, is_modified) VALUES (?, ?, ?, ?, 1)',
            (deck_id, site_id, version_id,
             json.dumps(data, ensure_ascii=False))).lastrowid

    def _slide_row(self, slide_id):
        row = self.conn.execute(
            'SELECT data_json, is_modified FROM deck_slides WHERE id=?',
            (slide_id,)).fetchone()
        data = json.loads(row['data_json']) if row['data_json'] else None
        return data, row['is_modified']

    def test_versions_get_tilde(self):
        cases = [
            ('3,86 Га', 3.86, '~ 3,86 Га'),
            (None, 2.5, '~ 2,5 Га'),
            ('16 000 кв. м', None, '~ 16 000 кв. м'),
            ('~ 5 Га', 5.0, '~ 5 Га'),
            (None, None, None),
            ('по запросу', None, 'по запросу'),
        ]
        ids = [self._raw_version(text, ha)[1] for text, ha, _ in cases]
        changed = schema._migrate_area_tilde(self.conn)
        self.assertEqual(changed, 3)
        for version_id, (text, ha, expected) in zip(ids, cases):
            with self.subTest(area_text=text, area_ha=ha):
                self.assertEqual(self._area_text(version_id), expected)
        value = self.conn.execute(
            'SELECT value FROM deck_settings WHERE key=?',
            (schema._AREA_TILDE_FLAG,)).fetchone()[0]
        self.assertEqual(value, '3')

    def test_second_run_changes_nothing(self):
        _, version_id = self._raw_version('3,86 Га', 3.86)
        schema._migrate_area_tilde(self.conn)
        self.conn.execute(
            'UPDATE site_slide_versions SET area_text=? WHERE id=?',
            ('7 Га', version_id))
        self.assertEqual(schema._migrate_area_tilde(self.conn), 0)
        self.assertEqual(self._area_text(version_id), '7 Га')

    def test_slide_override_gets_tilde_and_stays_modified(self):
        site_id, version_id = self._raw_version('3,86 Га', 3.86)
        slide_id = self._raw_slide(site_id, version_id, {
            'fields': {'area_text': '4 Га', 'address': 'Адрес'},
            'extra': {}})
        schema._migrate_area_tilde(self.conn)
        data, is_modified = self._slide_row(slide_id)
        self.assertEqual(
            data['fields'], {'area_text': '~ 4 Га', 'address': 'Адрес'})
        self.assertEqual(is_modified, 1)

    def test_override_equal_to_version_is_removed(self):
        site_id, version_id = self._raw_version('3,86 Га', 3.86)
        slide_id = self._raw_slide(site_id, version_id, {
            'fields': {'area_text': '3,86 Га'}, 'extra': {}})
        schema._migrate_area_tilde(self.conn)
        row = self.conn.execute(
            'SELECT data_json, is_modified FROM deck_slides WHERE id=?',
            (slide_id,)).fetchone()
        self.assertIsNone(row['data_json'])
        self.assertEqual(row['is_modified'], 0)

    def test_extra_texts_survive(self):
        site_id, version_id = self._raw_version('~ 5 Га', 5.0)
        slide_id = self._raw_slide(site_id, version_id, {
            'fields': {'area_text': '5 Га'},
            'extra': {'bottom_note': 'Строка'}})
        schema._migrate_area_tilde(self.conn)
        data, is_modified = self._slide_row(slide_id)
        self.assertEqual(
            data, {'fields': {}, 'extra': {'bottom_note': 'Строка'}})
        self.assertEqual(is_modified, 0)

    def test_broken_data_json_is_skipped(self):
        site_id, version_id = self._raw_version('3,86 Га', 3.86)
        slide_id = self._raw_slide(site_id, version_id, {})
        self.conn.execute(
            "UPDATE deck_slides SET data_json='{не json' WHERE id=?",
            (slide_id,))
        schema._migrate_area_tilde(self.conn)
        row = self.conn.execute(
            'SELECT data_json FROM deck_slides WHERE id=?',
            (slide_id,)).fetchone()
        self.assertEqual(row['data_json'], '{не json')


try:
    from lxml import etree
    from pptx import Presentation
    from decks import pptx_export as px
    _PPTX_OK = os.path.isfile(px.TEMPLATE_PATH)
except ImportError:
    _PPTX_OK = False


@unittest.skipUnless(_PPTX_OK, 'нет python-pptx или шаблона pptx')
class PptxLineBreakTest(unittest.TestCase):

    def test_crlf_is_not_escaped_in_slide_xml(self):
        data = {
            'title': 'Земельный участок', 'address': 'г. Тест,\r\nул. Мира, 1',
            'municipality': 'Тестовый м.о.', 'area_text': '~ 3,1 Га',
            'site_type': 'greenfield', 'ownership_form': 'Частная',
            'provision_form': 'В собственность',
            'land_category': 'Земли промышленности',
            'cadastral_numbers': '52:00:0000000:1\r\n52:00:0000000:2',
            'electricity_status': 'available', 'electricity_note': '3 МВт',
            'gas_status': 'possible', 'gas_note': None,
            'water_status': 'planned', 'water_note': None,
            'sewage_status': 'none', 'sewage_note': None,
            'functional_zoning': 'Зона\r\nпроизводства',
            'territorial_zone': 'П-3', 'vri': 'склад', 'zouit': 'нет',
            'description': 'Первая строка\r\nвторая строка',
            'info_url': None, 'photo_path': None, 'source_note': None,
            'object_kind': 'land', 'bottom_note': 'Низ\r\nслайда',
            'project_title': None,
        }
        view = {'data': data, 'service_note': 'Заметка\r\nисполнителя'}
        deck = {'title_text': 'Проект\r\nЗаявитель', 'title_date': '2026'}
        settings = {'contacts_phone': '+7 (000) 000-00-00',
                    'contacts_email': 'a@b.ru', 'contacts_site': 'www.example.ru'}
        raw = px.build_presentation(deck, [view], settings)
        prs = Presentation(io.BytesIO(raw))
        for slide in prs.slides:
            xml = etree.tostring(slide._element, encoding='unicode')
            self.assertNotIn('_x000D_', xml)
            if slide.has_notes_slide:
                notes_xml = etree.tostring(
                    slide.notes_slide._element, encoding='unicode')
                self.assertNotIn('_x000D_', notes_xml)


if __name__ == '__main__':
    unittest.main()
