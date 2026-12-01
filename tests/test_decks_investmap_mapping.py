# -*- coding: utf-8 -*-
"""Тесты decks/investmap_mapping.py: без Flask, БД и сети."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from decks import investmap_mapping as m
from decks import library

LAND = {
    'id': 1521049,
    'siteName': 'Земельный участок, площадью 3,86 га в р.п. Ардатов',
    'adressObject': 'Нижегородская область, Ардатовский муниципальный округ, '
                    'р.п. Ардатов, улица Советская, земельный участок 16',
    'municipality': 'Ардатовский муниципальный округ',
    'typeSites': ['Браунфилд'],
    'formatSites': ['Земельный участок'],
    'formOwnerships': ['Региональная'],
    'transactionForms': ['Аренда', 'Продажа'],
    'landArea': 3.86,
    'totalSiteArea': 3.86,
    'landCategory': ['Земли населенных пунктов'],
    'cadastralLandNumber': '52:51:0070003:238',
    'cadastralPropertyComplexNumber': '',
    'typesAuthorizedUses': ['Коммунальное обслуживание', 'Склад', 'Транспорт'],
    'photos': ['S3:file_storage/x_1'],
    'nameOwner': 'Не переносится',
    'inn': '000000000000',
    'contactPerson': '<p>Не переносится</p>',
    'powerSupply': {'availability': 'Возможно подключение', 'bandwidth': 0.0,
                    'otherFreePower': 'Для определения точки подключения...'},
    'gasSupply': {'availability': 'Возможно подключение'},
    'waterSupply': {'availability': 'Да', 'freePower': 12.5,
                    'availableCapacity': 40.0},
    'waterDisposal': {'availability': 'Нет', 'availableCapacity': 0.0,
                      'freePower': 0.0},
}

BUILDING = {
    'id': 3222242,
    'siteName': 'Магазин в с.Макарий ул.Школьная,д.33 Варнавинского м.о.',
    'adressObject': 'Варнавинский муниципальный округ,с.Макарий ул.Школьная,д.33',
    'municipality': 'Варнавинский муниципальный округ',
    'typeSites': ['Браунфилд'],
    'formatSites': ['Помещение'],
    'formOwnerships': ['Частная'],
    'transactionForms': ['Продажа'],
    'areaPropertyComplex': 93.4,
    'landCategory': [],
    'cadastralLandNumber': '',
    'cadastralPropertyComplexNumber': '52:06:0110011:310',
    'buildingSpecifications': 'кирпичное одноэтажное здание \n2015 года постройки.',
    'powerSupply': {'availability': 'Возможно подключение'},
    'gasSupply': {'availability': 'Нет'},
    'waterSupply': {'availability': 'Возможно подключение'},
    'waterDisposal': {'availability': 'Возможно подключение'},
}


class CleanTextTest(unittest.TestCase):

    def test_strips_html_and_entities(self):
        raw = ('<p>требуется получение ТУ,</p>\n\n<p>на текущий момент '
               'объект</p>\n\n<p>отапливается от &nbsp;автономной&nbsp;'
               'котельной &laquo;А&raquo;</p>\n')
        self.assertEqual(
            m.clean_text(raw),
            'требуется получение ТУ,\nна текущий момент объект\n'
            'отапливается от автономной котельной «А»')

    def test_br_and_empty(self):
        self.assertEqual(m.clean_text('а<br />б'), 'а\nб')
        for empty in (None, '', '  ', '<p>&nbsp;</p>'):
            with self.subTest(empty=empty):
                self.assertEqual(m.clean_text(empty), '')


class HelpersTest(unittest.TestCase):

    def test_format_number(self):
        self.assertEqual(m.format_number(3.86), '3,86')
        self.assertEqual(m.format_number(4.0), '4')
        self.assertEqual(m.format_number(93.4), '93,4')
        self.assertEqual(m.format_number(1234567.0), '1234567')

    def test_format_number_groups_thousands(self):
        self.assertEqual(m.format_number(18633.0, True), '18 633')
        self.assertEqual(m.format_number(5450.0, True), '5 450')
        self.assertEqual(m.format_number(1234567.5, True), '1 234 567,5')
        self.assertEqual(m.format_number(93.4, True), '93,4')
        self.assertEqual(m.format_number(999.0, True), '999')

    def test_land_category_short(self):
        long = ('Земли промышленности, энергетики, транспорта, связи, '
                'радиовещания, телевидения, информатики, земли для '
                'обеспечения космической деятельности, земли обороны, '
                'безопасности и земли иного специального назначения')
        self.assertEqual(m.short_land_category([long]),
                         'Земли промышленности и иного назначения')
        self.assertEqual(
            m.short_land_category(['Земли сельскохозяйственного назначения']),
            'Земли сельхозназначения')
        self.assertEqual(m.short_land_category(['Земли запаса']), 'Земли запаса')
        self.assertEqual(m.short_land_category([]), '')

    def test_site_type_code(self):
        self.assertEqual(m.site_type_code(['Гринфилд']), 'greenfield')
        self.assertEqual(m.site_type_code(['Браунфилд']), 'brownfield')
        self.assertEqual(m.site_type_code(['Что-то новое']), 'other')
        self.assertIsNone(m.site_type_code([]))

    def test_engineering_status(self):
        self.assertEqual(m.engineering_status({'availability': 'Да'}),
                         'available')
        self.assertEqual(
            m.engineering_status({'availability': 'Возможно подключение'}),
            'possible')
        self.assertEqual(m.engineering_status({'availability': 'Нет'}), 'none')
        self.assertEqual(m.engineering_status({'availability': 'иное'}),
                         'unknown')
        self.assertEqual(m.engineering_status(None), 'unknown')

    def test_engineering_note(self):
        self.assertEqual(
            m.engineering_note({'freePower': 12.5, 'availableCapacity': 40}, 'МВт'),
            'Свободно 12,5 МВт')
        self.assertEqual(
            m.engineering_note({'availableCapacity': 40.0}, 'МВт'),
            'Доступно 40 МВт')
        self.assertIsNone(
            m.engineering_note({'freePower': 0.0, 'availableCapacity': 0.0},
                               'МВт'))
        self.assertIsNone(m.engineering_note(None, 'МВт'))

    def test_area_always_with_tilde(self):
        self.assertEqual(m.area_fields({'landArea': 4.0}), (4.0, '~ 4 Га'))
        self.assertEqual(m.area_fields({'areaPropertyComplex': 93.4}),
                         (None, '~ 93,4 кв. м'))
        self.assertEqual(m.area_fields({'areaPropertyComplex': 18633}),
                         (None, '~ 18 633 кв. м'))
        self.assertEqual(m.area_fields({'landArea': 0}), (None, None))

    def test_snapshot_date_moscow(self):
        self.assertEqual(m._snapshot_date('2026-11-30 09:15:00'), '30.11.2026')
        self.assertEqual(m._snapshot_date('2026-12-01T08:00:00+00:00'),
                         '01.12.2026')
        # 22:30 UTC — уже следующий день по Москве.
        self.assertEqual(m._snapshot_date('2026-11-30T22:30:00+00:00'),
                         '01.12.2026')
        for bad in (None, '', 'не дата'):
            with self.subTest(bad=bad):
                self.assertEqual(m._snapshot_date(bad), '')


class PayloadToVersionTest(unittest.TestCase):

    def test_keys_match_library_fields(self):
        for payload in (LAND, BUILDING):
            data = m.payload_to_version_data(payload)
            self.assertEqual(set(data), set(library.VERSION_FIELDS))

    def test_land_plot(self):
        d = m.payload_to_version_data(LAND, '2026-11-30 09:15:00')
        self.assertEqual(d['title'], LAND['siteName'])
        self.assertEqual(d['site_type'], 'brownfield')
        self.assertEqual(d['area_ha'], 3.86)
        self.assertEqual(d['area_text'], '~ 3,86 Га')
        self.assertEqual(d['ownership_form'], 'Региональная')
        self.assertEqual(d['provision_form'], 'Аренда, Продажа')
        self.assertEqual(d['land_category'], 'Земли населенных пунктов')
        self.assertEqual(d['cadastral_numbers'], '52:51:0070003:238')
        self.assertEqual(d['vri'], 'Коммунальное обслуживание; Склад; Транспорт')
        self.assertEqual(d['electricity_status'], 'possible')
        self.assertIsNone(d['electricity_note'])
        self.assertEqual(d['gas_status'], 'possible')
        self.assertEqual(d['water_status'], 'available')
        self.assertEqual(d['water_note'], 'Свободно 12,5 куб. м/ч')
        self.assertEqual(d['sewage_status'], 'none')
        self.assertIsNone(d['sewage_note'])
        self.assertEqual(
            d['source_note'],
            'Инвестиционная карта РФ, Global ID 1521049, снимок от 30.11.2026')

    def test_building_area_in_square_metres(self):
        d = m.payload_to_version_data(BUILDING)
        self.assertIsNone(d['area_ha'])
        self.assertEqual(d['area_text'], '~ 93,4 кв. м')
        self.assertEqual(d['cadastral_numbers'], '52:06:0110011:310')
        self.assertIsNone(d['land_category'])
        self.assertEqual(
            d['description'], 'кирпичное одноэтажное здание\n2015 года постройки.')
        self.assertEqual(d['gas_status'], 'none')
        self.assertEqual(d['source_note'], 'Инвестиционная карта РФ, Global ID 3222242')

    def test_not_imported_fields_stay_empty(self):
        d = m.payload_to_version_data(LAND)
        for field in ('photo_path', 'info_url', 'functional_zoning',
                      'territorial_zone', 'zouit', 'district_id'):
            self.assertIsNone(d[field], field)

    def test_no_personal_data_in_result(self):
        text = ' '.join(str(v) for v in m.payload_to_version_data(LAND).values())
        self.assertNotIn('Не переносится', text)
        self.assertNotIn('000000000000', text)

    def test_result_passes_library_validation(self):
        for payload in (LAND, BUILDING):
            clean = library.clean_version_data(m.payload_to_version_data(payload))
            self.assertTrue(clean['title'])

    def test_title_fallback(self):
        d = m.payload_to_version_data({'id': 7, 'adressObject': 'г. Тест'})
        self.assertEqual(d['title'], 'г. Тест')
        d = m.payload_to_version_data({'id': 7})
        self.assertEqual(d['title'], 'Площадка 7')


if __name__ == '__main__':
    unittest.main()
