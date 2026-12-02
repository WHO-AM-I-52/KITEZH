# -*- coding: utf-8 -*-
"""Тесты decks/pptx_export.py: сборка презентации из шаблона."""
import io
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PIL import Image
from pptx import Presentation

from decks import pptx_export as px


def _view(**data):
    base = {
        'title': 'Земельный участок в д. Тестово', 'address': 'г. Тест,\nул. Мира, 1',
        'municipality': 'Тестовый м.о.', 'area_text': '~ 3,1 Га',
        'site_type': 'greenfield', 'ownership_form': 'Частная',
        'provision_form': 'В собственность', 'land_category': 'Земли промышленности',
        'cadastral_numbers': '52:00:0000000:1\n52:00:0000000:2',
        'electricity_status': 'available', 'electricity_note': '3 МВт',
        'gas_status': 'possible', 'gas_note': None,
        'water_status': 'planned', 'water_note': None,
        'sewage_status': 'none', 'sewage_note': None,
        'functional_zoning': 'Производственная зона', 'territorial_zone': 'П-3',
        'vri': 'склад', 'zouit': 'нет', 'description': None,
        'info_url': 'https://example.org/card/1', 'photo_path': None,
        'source_note': None, 'object_kind': 'land',
        'bottom_note': None, 'project_title': None,
    }
    base.update(data)
    return {'data': base, 'service_note': data.pop('service_note', None)}


DECK = {'title_text': 'Проект\nЗаявитель', 'title_date': '2026'}
SETTINGS = {'contacts_phone': '+7 (000) 000-00-00',
            'contacts_email': 'a@b.ru', 'contacts_site': 'www.example.ru'}


def _texts(slide):
    out = []
    for shape in px._walk(slide.shapes):
        if shape.has_text_frame:
            out.append(shape.text_frame.text)
    return '\n'.join(out)


def _build(slides, **kw):
    data = px.build_presentation(DECK, slides, SETTINGS, **kw)
    return Presentation(io.BytesIO(data))


@unittest.skipUnless(os.path.isfile(px.TEMPLATE_PATH), 'нет шаблона pptx')
class PptxExportTest(unittest.TestCase):

    def test_slide_count_and_order(self):
        prs = _build([_view(title='A'), _view(title='B', object_kind='building')])
        slides = list(prs.slides)
        self.assertEqual(len(slides), 4)
        self.assertIn('Проект', _texts(slides[0]))
        self.assertIn('A', _texts(slides[1]))
        self.assertIn('B', _texts(slides[2]))
        self.assertIn('a@b.ru', _texts(slides[3]))

    def test_empty_deck_has_title_and_contacts(self):
        self.assertEqual(len(list(_build([]).slides)), 2)

    def test_no_unreplaced_tokens(self):
        prs = _build([_view(), _view(object_kind='room')])
        for slide in prs.slides:
            self.assertNotIn('{{', _texts(slide))
            self.assertNotIn('{{', slide.notes_slide.notes_text_frame.text
                             if slide.has_notes_slide else '')

    def test_title_line_break_and_year(self):
        title = list(_build([]).slides)[0]
        text = _texts(title)
        self.assertIn('2026', text)
        self.assertIn('Проект', text)
        self.assertIn('Заявитель', text)

    def test_land_and_building_variants(self):
        prs = _build([_view(), _view(object_kind='building'),
                      _view(object_kind='room')])
        land, building, room = list(prs.slides)[1:4]
        self.assertIn('Категория земель', _texts(land))
        self.assertIn('Площадь земельного участка', _texts(land))
        for slide, label in ((building, 'Здание'), (room, 'Помещение')):
            text = _texts(slide)
            self.assertIn('Вид объекта', text)
            self.assertIn(label, text)
            self.assertIn('Площадь здания согласно выписки ЕГРН', text)
            self.assertNotIn('Категория земель', text)

    def test_engineering_texts(self):
        text = _texts(list(_build([_view()]).slides)[1])
        self.assertIn('Имеется 3 МВт', text)
        self.assertIn('Имеется возможность подключения', text)
        self.assertIn('Получены ТУ', text)
        self.assertIn('Отсутствует', text)
        self.assertEqual(px.engineering_text(None, None),
                         'Требуется уточнение')

    def test_site_type_and_cadastral_single_line(self):
        text = _texts(list(_build([_view()]).slides)[1])
        self.assertIn('Greenfield', text)
        self.assertNotIn('свободная площадка', text)
        self.assertIn('52:00:0000000:1 52:00:0000000:2', text)

    def test_cadastral_absent(self):
        text = _texts(list(_build([_view(cadastral_numbers=None)]).slides)[1])
        self.assertIn('Кадастровый номер: отсутствует', text)

    def test_notes_contain_service_data(self):
        view = _view(description='Описание площадки')
        view['service_note'] = 'Проверить ТУ'
        notes = list(_build([view]).slides)[1].notes_slide.notes_text_frame.text
        for part in ('Функциональное зонирование: Производственная зона',
                     'Территориальная зона: П-3', 'ВРИ: склад', 'ЗОУИТ: нет',
                     'Описание: Описание площадки',
                     'Заметка исполнителя: Проверить ТУ'):
            self.assertIn(part, notes)

    def test_info_link_set_and_removed(self):
        prs = _build([_view(), _view(info_url=None),
                      _view(info_url='javascript:alert(1)')])
        with_link, no_link, bad_link = list(prs.slides)[1:4]
        pic = px._find(with_link.shapes, px.INFO_SHAPE)
        self.assertEqual(pic.click_action.hyperlink.address,
                         'https://example.org/card/1')
        for slide in (no_link, bad_link):
            with self.assertRaises(px.PptxExportError):
                px._find(slide.shapes, px.INFO_SHAPE)

    def test_photo_replaced_and_cropped(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'p.png')
            Image.new('RGB', (400, 100), (200, 30, 30)).save(path)
            prs = _build([_view(photo_path='p.png')],
                         photo_resolver=lambda name: os.path.join(tmp, name))
            pic = px._find(list(prs.slides)[1].shapes, px.PHOTO_SHAPE)
            self.assertEqual(pic.image.size, (400, 100))
            self.assertGreater(pic.crop_left, 0)
            self.assertEqual(pic.crop_top, 0)

    def test_missing_photo_keeps_placeholder(self):
        prs = _build([_view(photo_path='none.png')],
                     photo_resolver=lambda name: '/no/such/file.png')
        pic = px._find(list(prs.slides)[1].shapes, px.PHOTO_SHAPE)
        self.assertNotEqual(pic.image.size, (400, 100))

    def test_missing_template(self):
        with self.assertRaises(px.PptxExportError):
            px.build_presentation(DECK, [], SETTINGS,
                                  template_path='/no/such/template.pptx')


if __name__ == '__main__':
    unittest.main()
