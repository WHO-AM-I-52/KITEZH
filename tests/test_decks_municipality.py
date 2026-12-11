# -*- coding: utf-8 -*-
"""Тесты вывода муниципалитета на слайде (decks.pptx_export).

Основная часть выводится шрифтом шаблона, пояснение в скобках — отдельным
run размером 12 пт; «г.о.г.Нижний Новгород» заменяется на «г.Н.Новгород».
"""
import io
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

try:
    from pptx import Presentation
    from pptx.util import Pt
    from decks import pptx_export as px
    _PPTX_OK = os.path.isfile(px.TEMPLATE_PATH)
except ImportError:
    _PPTX_OK = False

LONG = ('г.о.г.Нижний Новгород '
        '(административно-территориальное образование Кстовский район)')
NOTE = '(административно-территориальное образование Кстовский район)'


@unittest.skipUnless(_PPTX_OK, 'нет python-pptx или шаблона pptx')
class SplitMunicipalityTest(unittest.TestCase):

    def test_note_in_parentheses_is_split_and_replaced(self):
        self.assertEqual(px.split_municipality(LONG),
                         ('г.Н.Новгород', NOTE))

    def test_plain_value_is_kept(self):
        self.assertEqual(
            px.split_municipality('Ардатовский муниципальный округ'),
            ('Ардатовский муниципальный округ', ''))

    def test_replacement_only_for_exact_main_part(self):
        self.assertEqual(px.split_municipality('г.о.г.Нижний Новгород'),
                         ('г.Н.Новгород', ''))
        self.assertEqual(px.split_municipality('г.о.г.Нижний Новгород-2'),
                         ('г.о.г.Нижний Новгород-2', ''))

    def test_only_parentheses(self):
        self.assertEqual(px.split_municipality('(в скобках)'),
                         ('(в скобках)', ''))

    def test_empty(self):
        for empty in (None, '', '   '):
            with self.subTest(empty=empty):
                self.assertEqual(px.split_municipality(empty), ('', ''))


@unittest.skipUnless(_PPTX_OK, 'нет python-pptx или шаблона pptx')
class MunicipalityOnSlideTest(unittest.TestCase):

    def _build(self, municipality):
        data = {
            'title': 'Земельный участок', 'address': 'г. Тест, ул. Мира, 1',
            'municipality': municipality, 'area_text': '~ 3,1 Га',
            'site_type': 'greenfield', 'ownership_form': 'Частная',
            'provision_form': 'В собственность',
            'land_category': 'Земли промышленности',
            'cadastral_numbers': '52:00:0000000:1',
            'electricity_status': 'available', 'electricity_note': None,
            'gas_status': 'possible', 'gas_note': None,
            'water_status': 'planned', 'water_note': None,
            'sewage_status': 'none', 'sewage_note': None,
            'functional_zoning': None, 'territorial_zone': None,
            'vri': None, 'zouit': None, 'description': None,
            'info_url': None, 'photo_path': None, 'source_note': None,
            'object_kind': 'land', 'bottom_note': None,
            'project_title': None,
        }
        deck = {'title_text': 'Проект', 'title_date': '2026'}
        settings = {'contacts_phone': '+7 (000) 000-00-00',
                    'contacts_email': 'a@b.ru', 'contacts_site': 'www.example.ru'}
        raw = px.build_presentation(
            deck, [{'data': data, 'service_note': None}], settings)
        return Presentation(io.BytesIO(raw))

    def _runs(self, prs, needle):
        for shape in px._walk(prs.slides[1].shapes):
            if shape.has_text_frame and needle in shape.text_frame.text:
                return shape.text_frame.paragraphs[0].runs
        return None

    def test_note_is_a_separate_12pt_run(self):
        runs = self._runs(self._build(LONG), 'Н.Новгород')
        self.assertIsNotNone(runs)
        self.assertEqual([r.text for r in runs],
                         ['г.Н.Новгород', ' ' + NOTE])
        self.assertEqual(runs[1].font.size, Pt(12))
        self.assertNotEqual(runs[0].font.size, Pt(12))

    def test_plain_value_is_one_run(self):
        runs = self._runs(self._build('Ардатовский муниципальный округ'),
                          'Ардатовский')
        self.assertIsNotNone(runs)
        self.assertEqual([r.text for r in runs],
                         ['Ардатовский муниципальный округ'])


if __name__ == '__main__':
    unittest.main()
