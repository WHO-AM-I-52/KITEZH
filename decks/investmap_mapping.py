# -*- coding: utf-8 -*-
# decks/investmap_mapping.py — преобразование API-снимка Инвестиционной карты РФ
# в данные версии площадки библиотеки (без БД и без сети).
#
# Не переносятся: фото, зонирование, ЗОУИТ, ссылка «i» и персональные данные
# (собственник, ИНН, контакты). HTML из текстов API очищается.

import html
import re
from datetime import datetime, timedelta, timezone

MSK = timezone(timedelta(hours=3))

SITE_TYPES = {
    'гринфилд': 'greenfield',
    'браунфилд': 'brownfield',
}

# Значение availability в API -> статус библиотеки. Остальное -> unknown.
STATUS_MAP = {
    'да': 'available',
    'возможно подключение': 'possible',
    'нет': 'none',
}

# Ключ инженерии библиотеки -> (блок API, единица мощности).
RESOURCES = (
    ('electricity', 'powerSupply', 'МВт'),
    ('gas', 'gasSupply', 'куб. м/ч'),
    ('water', 'waterSupply', 'куб. м/ч'),
    ('sewage', 'waterDisposal', 'куб. м/ч'),
)

# Сокращения длинных категорий земель (по началу строки).
LAND_CATEGORY_SHORT = (
    ('Земли промышленности', 'Земли промышленности и иного назначения'),
    ('Земли сельскохозяйственного назначения', 'Земли сельхозназначения'),
    ('Земли особо охраняемых территорий',
     'Земли особо охраняемых территорий'),
)

# formatSites в API: «Земельный участок», «Здания и сооружения», «Помещение».
# Ключевое слово (без учёта регистра) -> вид объекта библиотеки.
OBJECT_KIND_KEYWORDS = (
    ('помещ', 'room'),
    ('здани', 'building'),
    ('сооруж', 'building'),
    ('участ', 'land'),
)

_TAG_BREAK = re.compile(r'(?i)<\s*br\s*/?\s*>|</\s*(p|div|li|h\d)\s*>')
_TAG = re.compile(r'<[^>]+>')
_SPACES = re.compile(r'[ \t\r\f\v]+')
_BLANK_LINES = re.compile(r'\n\s*\n+')


def clean_text(value) -> str:
    """Текст без HTML-тегов и сущностей; пустое значение -> ''."""
    if value is None:
        return ''
    text = str(value)
    text = _TAG_BREAK.sub('\n', text)
    text = _TAG.sub('', text)
    text = html.unescape(text).replace('\xa0', ' ')
    text = _SPACES.sub(' ', text)
    text = '\n'.join(line.strip() for line in text.split('\n'))
    text = _BLANK_LINES.sub('\n', text)
    return text.strip()


def _list_text(value, sep=', ') -> str:
    if not isinstance(value, list):
        return clean_text(value)
    parts = [clean_text(x) for x in value]
    return sep.join(p for p in parts if p)


def _number(value):
    """Число из API или None (пустое, нулевое и нечисловое -> None)."""
    if value in (None, ''):
        return None
    try:
        number = float(str(value).strip().replace(',', '.'))
    except ValueError:
        return None
    return number if number > 0 else None


def format_number(number: float, group: bool = False) -> str:
    """3.86 -> '3,86'; 4.0 -> '4'; не более двух знаков.

    group=True разделяет тысячи пробелом: 18633 -> '18 633'.
    """
    text = ('%.2f' % number).rstrip('0').rstrip('.')
    whole, _, fraction = text.partition('.')
    if group:
        whole = '{:,}'.format(int(whole)).replace(',', ' ')
    return whole + (',' + fraction if fraction else '')


def short_land_category(value) -> str:
    items = value if isinstance(value, list) else [value]
    out = []
    for item in items:
        text = clean_text(item)
        if not text:
            continue
        for prefix, short in LAND_CATEGORY_SHORT:
            if text.startswith(prefix):
                text = short
                break
        out.append(text)
    return ', '.join(out)


def site_type_code(value):
    items = value if isinstance(value, list) else [value]
    for item in items:
        text = clean_text(item).casefold()
        if text in SITE_TYPES:
            return SITE_TYPES[text]
    return 'other' if any(clean_text(i) for i in items) else None


def object_kind_code(payload: dict) -> str:
    """Вид объекта: land / building / room.

    Сначала по formatSites; если значение не распознано — по площадям:
    есть площадь объекта, но нет площади участка -> здание; иначе участок.
    """
    items = payload.get('formatSites')
    items = items if isinstance(items, list) else [items]
    for item in items:
        text = clean_text(item).casefold()
        for keyword, code in OBJECT_KIND_KEYWORDS:
            if keyword in text:
                return code
    if (_number(payload.get('landArea')) is None
            and _number(payload.get('areaPropertyComplex')) is not None):
        return 'building'
    return 'land'


def area_fields(payload: dict):
    """(area_ha, area_text): участок — в га; здание или помещение — в кв. м.

    Текст площади всегда с тильдой, как на слайдах-образцах: «~ 3,86 Га»,
    «~ 18 633 кв. м».
    """
    land = _number(payload.get('landArea'))
    if land is not None:
        return round(land, 4), '~ ' + format_number(land, True) + ' Га'
    building = _number(payload.get('areaPropertyComplex'))
    if building is not None:
        return None, '~ ' + format_number(building, True) + ' кв. м'
    return None, None


def engineering_status(block) -> str:
    if not isinstance(block, dict):
        return 'unknown'
    key = clean_text(block.get('availability')).casefold()
    return STATUS_MAP.get(key, 'unknown')


def engineering_note(block, unit: str):
    """Короткая строка про мощность; без пояснений API и нулевых значений."""
    if not isinstance(block, dict):
        return None
    free = _number(block.get('freePower'))
    if free is not None:
        return 'Свободно %s %s' % (format_number(free), unit)
    available = _number(block.get('availableCapacity'))
    if available is not None:
        return 'Доступно %s %s' % (format_number(available), unit)
    return None


def _snapshot_date(fetched_at) -> str:
    """Дата снимка ДД.ММ.ГГГГ по Москве.

    Принимает '2026-11-30 09:15:00' и ISO '2026-11-30T09:15:00+00:00';
    время без пояснения часового пояса считается UTC.
    """
    try:
        moment = datetime.fromisoformat(str(fetched_at or '').strip())
    except ValueError:
        return ''
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(MSK).strftime('%d.%m.%Y')


def payload_to_version_data(payload: dict, fetched_at=None) -> dict:
    """Данные версии площадки (ключи как у library.VERSION_FIELDS)."""
    global_id = payload.get('id')
    title = (clean_text(payload.get('siteName'))
             or clean_text(payload.get('adressObject'))
             or 'Площадка %s' % global_id)
    area_ha, area_text = area_fields(payload)
    cadastral = (clean_text(payload.get('cadastralLandNumber'))
                 or clean_text(payload.get('cadastralPropertyComplexNumber')))
    description = (clean_text(payload.get('buildingSpecifications'))
                   or clean_text(payload.get('characteristicsCapitalBuildings')))
    source = 'Инвестиционная карта РФ, Global ID %s' % global_id
    date = _snapshot_date(fetched_at)
    if date:
        source += ', снимок от %s' % date

    data = {
        'title': title,
        'address': clean_text(payload.get('adressObject')) or None,
        'municipality': clean_text(payload.get('municipality')) or None,
        'district_id': None,
        'area_ha': area_ha,
        'area_text': area_text,
        'site_type': site_type_code(payload.get('typeSites')),
        'ownership_form': _list_text(payload.get('formOwnerships')) or None,
        'provision_form': _list_text(payload.get('transactionForms')) or None,
        'land_category': short_land_category(payload.get('landCategory')) or None,
        'cadastral_numbers': cadastral or None,
        'functional_zoning': None,
        'territorial_zone': None,
        'vri': _list_text(payload.get('typesAuthorizedUses'), '; ') or None,
        'zouit': None,
        'description': description or None,
        'info_url': None,
        'photo_path': None,
        'source_note': source,
        'object_kind': object_kind_code(payload),
    }
    for key, block_name, unit in RESOURCES:
        block = payload.get(block_name)
        data[key + '_status'] = engineering_status(block)
        data[key + '_note'] = engineering_note(block, unit)
    return data
