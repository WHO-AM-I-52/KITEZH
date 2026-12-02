# -*- coding: utf-8 -*-
"""Тесты decks/export_name.py: имя файла презентации."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from decks.export_name import export_filename


class ExportFilenameTest(unittest.TestCase):

    def test_with_number(self):
        self.assertEqual(export_filename('КРНО-12/2026', 5),
                         'Подборка_КРНО-12_2026.pptx')

    def test_spaces_become_underscores(self):
        self.assertEqual(export_filename('№ 12 от 01.12', 5),
                         'Подборка_№_12_от_01.12.pptx')

    def test_without_number_uses_request_id(self):
        for empty in (None, '', '   ', '///'):
            with self.subTest(value=empty):
                self.assertEqual(export_filename(empty, 7),
                                 'Подборка_обращение_7.pptx')

    def test_forbidden_characters_removed(self):
        name = export_filename('a<b>:"c\\|?*d', 1)
        for ch in '<>:"\\|?*/':
            self.assertNotIn(ch, name)
        self.assertTrue(name.endswith('.pptx'))

    def test_long_number_is_trimmed(self):
        name = export_filename('1' * 500, 1)
        self.assertLessEqual(len(name), len('Подборка_') + 80 + len('.pptx'))


if __name__ == '__main__':
    unittest.main()
