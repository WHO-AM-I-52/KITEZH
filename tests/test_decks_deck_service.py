# -*- coding: utf-8 -*-
"""Тесты decks/deck_service.py на временной SQLite-БД (без Flask и сети)."""
import os
import sqlite3
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from decks import deck_service as ds
from decks import library
from decks.deck_service import DeckError
from decks.schema import ensure_schema


class DeckServiceTest(unittest.TestCase):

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
        self.conn.execute(
            "INSERT INTO requests VALUES (1, 'для строительства ИТ техно-хаба', "
            "'ПАО «Сбербанк»', 'Публичное акционерное общество «Сбербанк»', "
            "'2026-11-30')")
        self.deck = ds.ensure_deck(self.conn, 1, user_id=7)

    def _site(self, title='Площадка', **extra):
        data = {'title': title, 'area_text': '~ 3,86 Га',
                'gas_status': 'possible'}
        data.update(extra)
        site_id, _ = library.create_site(self.conn, data, user_id=1)
        return site_id

    def _slide(self, site_id=None):
        site_id = site_id or self._site()
        return ds.add_site(self.conn, self.deck['id'], site_id, 7)

    def _view(self, slide_id):
        return [s for s in ds.list_slides(self.conn, self.deck['id'])
                if s['id'] == slide_id][0]

    # ── подборка ──────────────────────────────────────────────────────────────────────────

    def test_deck_title_is_built_from_request(self):
        self.assertEqual(self.deck['status'], 'draft')
        self.assertEqual(
            self.deck['title_text'],
            'для строительства ИТ техно-хаба\nПАО «Сбербанк»')
        self.assertEqual(self.deck['title_date'], '2026')
        self.assertEqual(self.deck['created_by'], 7)

    def test_title_falls_back_to_full_name_and_current_year(self):
        self.conn.execute(
            "INSERT INTO requests (id, applicant_full_name) VALUES (2, 'ООО Ромашка')")
        deck = ds.ensure_deck(self.conn, 2, 7)
        self.assertEqual(deck['title_text'], 'ООО Ромашка')
        self.assertEqual(len(deck['title_date']), 4)
        self.assertTrue(deck['title_date'].isdigit())

    def test_ensure_deck_is_idempotent(self):
        again = ds.ensure_deck(self.conn, 1, 99)
        self.assertEqual(again['id'], self.deck['id'])
        self.assertEqual(self.conn.execute(
            "SELECT COUNT(*) FROM request_decks").fetchone()[0], 1)

    def test_unknown_request(self):
        with self.assertRaises(DeckError):
            ds.ensure_deck(self.conn, 999, 7)

    def test_update_title_and_settings(self):
        ds.update_title(self.conn, self.deck['id'], ' Новый текст ', '2027')
        deck = ds.get_deck(self.conn, 1)
        self.assertEqual((deck['title_text'], deck['title_date']),
                         ('Новый текст', '2027'))
        settings = ds.get_settings(self.conn)
        self.assertEqual(settings['title_heading'], 'ИНВЕСТИЦИОННЫЕ ПЛОЩАДКИ')
        self.assertEqual(settings['contacts_email'], 'krno@nn-invest.ru')

    # ── добавление, порядок, удаление ────────────────────────────────────────────

    def test_add_sites_in_order_with_current_version(self):
        a, b = self._site('А'), self._site('Б')
        library.add_version(self.conn, a, {'title': 'А2'}, 1)
        s1 = ds.add_site(self.conn, self.deck['id'], a, 7)
        s2 = ds.add_site(self.conn, self.deck['id'], b, 7)
        slides = ds.list_slides(self.conn, self.deck['id'])
        self.assertEqual([s['id'] for s in slides], [s1, s2])
        self.assertEqual([s['slide_order'] for s in slides], [1, 2])
        self.assertEqual(slides[0]['version_no'], 2)
        self.assertEqual(slides[0]['data']['title'], 'А2')

    def test_site_cannot_be_added_twice_or_inactive_or_missing(self):
        site_id = self._site()
        ds.add_site(self.conn, self.deck['id'], site_id, 7)
        with self.assertRaises(DeckError):
            ds.add_site(self.conn, self.deck['id'], site_id, 7)
        other = self._site('Другая')
        library.set_active(self.conn, other, False)
        with self.assertRaises(DeckError):
            ds.add_site(self.conn, self.deck['id'], other, 7)
        with self.assertRaises(DeckError):
            ds.add_site(self.conn, self.deck['id'], 9999, 7)

    def test_move_and_remove_keep_order_compact(self):
        ids = [self._slide(self._site(t)) for t in ('А', 'Б', 'В')]
        ds.move_slide(self.conn, ids[2], -1)
        titles = [s['data']['title'] for s in ds.list_slides(self.conn, self.deck['id'])]
        self.assertEqual(titles, ['А', 'В', 'Б'])
        ds.move_slide(self.conn, ids[0], -1)  # выше первого некуда
        ds.move_slide(self.conn, ids[1], +5)  # дальше последнего некуда
        titles = [s['data']['title'] for s in ds.list_slides(self.conn, self.deck['id'])]
        self.assertEqual(titles, ['А', 'В', 'Б'])
        ds.remove_slide(self.conn, ids[2])
        slides = ds.list_slides(self.conn, self.deck['id'])
        self.assertEqual([s['slide_order'] for s in slides], [1, 2])
        self.assertEqual(len(slides), 2)
        with self.assertRaises(DeckError):
            ds.remove_slide(self.conn, ids[2])

    def test_removed_site_can_be_added_again(self):
        site_id = self._site()
        slide_id = ds.add_site(self.conn, self.deck['id'], site_id, 7)
        ds.remove_slide(self.conn, slide_id)
        ds.add_site(self.conn, self.deck['id'], site_id, 7)

    # ── правки слайда ────────────────────────────────────────────────────────────────

    def test_only_differences_are_stored(self):
        slide_id = self._slide()
        ds.update_slide(self.conn, slide_id, {
            'title': 'Площадка',          # как в библиотеке -> не правка
            'area_text': '~ 4 Га',        # правка
            'address': '  ',              # пусто и в библиотеке пусто
            'gas_status': 'possible',     # как в библиотеке
        })
        view = self._view(slide_id)
        self.assertEqual(view['overrides'], {'area_text': '~ 4 Га'})
        self.assertTrue(view['is_modified'])
        self.assertEqual(view['data']['area_text'], '~ 4 Га')
        self.assertEqual(view['base']['area_text'], '~ 3,86 Га')
        # Библиотека не изменилась.
        site = library.get_site(self.conn, view['site_id'])
        self.assertEqual(site['area_text'], '~ 3,86 Га')

    def test_returning_to_library_value_removes_override(self):
        slide_id = self._slide()
        ds.update_slide(self.conn, slide_id, {'area_text': '~ 4 Га'})
        ds.update_slide(self.conn, slide_id, {'area_text': '~ 3,86 Га'})
        view = self._view(slide_id)
        self.assertEqual(view['overrides'], {})
        self.assertFalse(view['is_modified'])
        row = self.conn.execute(
            "SELECT data_json FROM deck_slides WHERE id=?", (slide_id,)).fetchone()
        self.assertIsNone(row['data_json'])

    def test_clearing_field_is_an_override(self):
        slide_id = self._slide()
        ds.update_slide(self.conn, slide_id, {'area_text': ''})
        view = self._view(slide_id)
        self.assertEqual(view['overrides'], {'area_text': None})
        self.assertIsNone(view['data']['area_text'])

    def test_statuses_and_kind_are_validated(self):
        slide_id = self._slide()
        with self.assertRaises(DeckError):
            ds.update_slide(self.conn, slide_id, {'water_status': 'maybe'})
        with self.assertRaises(DeckError):
            ds.update_slide(self.conn, slide_id, {'object_kind': 'castle'})
        with self.assertRaises(DeckError):
            ds.update_slide(self.conn, slide_id, {'title': '  '})
        ds.update_slide(self.conn, slide_id,
                        {'water_status': 'planned', 'object_kind': 'building'})
        view = self._view(slide_id)
        self.assertEqual(view['data']['water_status'], 'planned')
        self.assertEqual(view['data']['object_kind'], 'building')

    def test_photo_district_and_area_ha_are_not_editable(self):
        slide_id = self._slide()
        for field in ('photo_path', 'district_id', 'area_ha', 'no_such_field'):
            with self.subTest(field=field):
                with self.assertRaises(DeckError):
                    ds.update_slide(self.conn, slide_id, {field: 'x'})

    def test_extra_texts_and_service_note(self):
        slide_id = self._slide()
        ds.update_slide(
            self.conn, slide_id, {},
            extra={'bottom_note': 'Площадь проектируемого объекта – 16000 кв. м.',
                   'project_title': 'Завод по производству БАД'},
            service_note='Решение Совета от 16.02.2026')
        view = self._view(slide_id)
        self.assertEqual(view['data']['bottom_note'],
                         'Площадь проектируемого объекта – 16000 кв. м.')
        self.assertEqual(view['data']['project_title'], 'Завод по производству БАД')
        self.assertEqual(view['service_note'], 'Решение Совета от 16.02.2026')
        # Тексты слайда — не правка площадки.
        self.assertFalse(view['is_modified'])
        ds.update_slide(self.conn, slide_id, {}, extra={'bottom_note': ''})
        view = self._view(slide_id)
        self.assertIsNone(view['data']['bottom_note'])
        self.assertEqual(view['data']['project_title'], 'Завод по производству БАД')
        self.assertEqual(view['service_note'], 'Решение Совета от 16.02.2026')
        with self.assertRaises(DeckError):
            ds.update_slide(self.conn, slide_id, {}, extra={'zzz': 'x'})

    def test_reset_removes_field_overrides_only(self):
        slide_id = self._slide()
        ds.update_slide(self.conn, slide_id, {'area_text': '~ 4 Га'},
                        extra={'bottom_note': 'Строка'})
        ds.reset_slide(self.conn, slide_id)
        view = self._view(slide_id)
        self.assertEqual(view['overrides'], {})
        self.assertFalse(view['is_modified'])
        self.assertEqual(view['data']['area_text'], '~ 3,86 Га')
        self.assertEqual(view['data']['bottom_note'], 'Строка')

    # ── версии библиотеки ────────────────────────────────────────────────────────────

    def test_library_update_does_not_change_existing_slide(self):
        site_id = self._site()
        slide_id = self._slide(site_id)
        library.add_version(self.conn, site_id, {'area_text': '~ 5 Га'}, 1)
        view = self._view(slide_id)
        self.assertTrue(view['has_newer_version'])
        self.assertEqual(view['version_no'], 1)
        self.assertEqual(view['data']['area_text'], '~ 3,86 Га')

    def test_refresh_moves_to_current_version_and_keeps_real_overrides(self):
        site_id = self._site()
        slide_id = self._slide(site_id)
        ds.update_slide(self.conn, slide_id,
                        {'area_text': '~ 4 Га', 'address': 'Наш адрес'})
        library.add_version(
            self.conn, site_id, {'area_text': '~ 4 Га', 'description': 'Новое'}, 1)
        self.assertTrue(ds.refresh_slide_version(self.conn, slide_id))
        view = self._view(slide_id)
        self.assertFalse(view['has_newer_version'])
        self.assertEqual(view['version_no'], 2)
        # area_text совпал с новой версией -> правка снята; address остался.
        self.assertEqual(view['overrides'], {'address': 'Наш адрес'})
        self.assertEqual(view['data']['description'], 'Новое')
        self.assertTrue(view['is_modified'])
        self.assertFalse(ds.refresh_slide_version(self.conn, slide_id))

    def test_deactivated_site_is_marked_but_slide_stays(self):
        site_id = self._site()
        slide_id = self._slide(site_id)
        library.set_active(self.conn, site_id, False)
        view = self._view(slide_id)
        self.assertFalse(view['site_active'])
        self.assertEqual(view['data']['title'], 'Площадка')

    def test_broken_data_json_is_ignored(self):
        slide_id = self._slide()
        self.conn.execute(
            "UPDATE deck_slides SET data_json='{не json' WHERE id=?", (slide_id,))
        view = self._view(slide_id)
        self.assertEqual(view['overrides'], {})
        self.assertEqual(view['data']['title'], 'Площадка')


if __name__ == '__main__':
    unittest.main()
