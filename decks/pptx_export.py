# -*- coding: utf-8 -*-
"""Экспорт подборки в PPTX (decks), без Flask.

Берёт шаблон decks/pptx_templates/deck_template.pptx (слайды по порядку:
титул, земельный участок, здание или помещение, контакты) и подставляет
данные вместо меток {{NAME}}. Слайд площадки копируется по числу площадок.
Данные слайдов принимаются в виде, который возвращает
deck_service.list_slides(); обращений к БД здесь нет.
"""
import copy
import io
import os
import re

from lxml import etree
from pptx import Presentation
from pptx.oxml.ns import qn
from pptx.text.text import _Run
from pptx.util import Pt

from decks.labels import OBJECT_KIND_LABELS

TEMPLATE_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    'pptx_templates', 'deck_template.pptx')

# Позиции слайдов в шаблоне.
IDX_TITLE, IDX_LAND, IDX_BUILDING, IDX_CONTACTS = 0, 1, 2, 3

PHOTO_SHAPE = 'Рисунок 5'      # заглушка фото
INFO_SHAPE = 'Рисунок 92'      # значок «i»

AREA_LABEL_LAND = 'Площадь земельного участка'
AREA_LABEL_BUILDING = 'Площадь здания согласно выписки ЕГРН'

# Муниципалитет: основная часть выводится шрифтом шаблона, пояснение в
# скобках, например «(административно-территориальное образование ...)»,
# уменьшенным шрифтом. Замены применяются к основной части целиком.
MUNICIPALITY_TOKEN = '{{MUNICIPALITY}}'
MUNICIPALITY_NOTE_SIZE = Pt(12)
MUNICIPALITY_REPLACEMENTS = {
    'г.о.г.Нижний Новгород': 'г.Н.Новгород',
}

# Статус инженерии -> текст на слайде (согласовано с заказчиком).
ENGINEERING_TEXT = {
    'available': 'Имеется',
    'possible': 'Имеется возможность подключения',
    'planned': 'Получены ТУ',
    'none': 'Отсутствует',
    'unknown': 'Требуется уточнение',
}
ENGINEERING_TOKENS = (
    ('electricity', 'ELEC_STATUS'), ('gas', 'GAS_STATUS'),
    ('water', 'WATER_STATUS'), ('sewage', 'SEWAGE_STATUS'),
)

_TOKEN_RE = re.compile(r'\{\{([A-Z_]+)\}\}')


class PptxExportError(RuntimeError):
    """Ошибка сборки презентации; текст можно показать пользователю."""


def _s(value):
    """Текст без пробелов по краям; переводы строк приводятся к \\n.

    Из textarea приходит \\r\\n; одиночный \\r python-pptx записал бы в XML
    как _x000D_.
    """
    text = str(value).strip() if value is not None else ''
    return text.replace('\r\n', '\n').replace('\r', '\n')


def _one_line(value):
    return ' '.join(_s(value).split())


def _walk(shapes):
    for shape in shapes:
        yield shape
        if shape.shape_type == 6:  # GROUP
            yield from _walk(shape.shapes)


def _find(shapes, name):
    for shape in _walk(shapes):
        if shape.name == name:
            return shape
    raise PptxExportError('В шаблоне нет элемента «%s»' % name)


def _set_run_text(run, value):
    """Текст в run; переводы строк становятся разрывами строки."""
    parts = value.split('\n')
    run.text = parts[0]
    r = run._r
    for part in reversed(parts[1:]):
        new_r = copy.deepcopy(r)
        new_r.find(qn('a:t')).text = part
        br = etree.SubElement(r.getparent(), qn('a:br'))
        rpr = r.find(qn('a:rPr'))
        if rpr is not None:
            br.append(copy.deepcopy(rpr))
        r.addnext(new_r)
        r.addnext(br)


def _fill_tokens(slide, values):
    """Заменяет метки {{NAME}} во всех текстовых блоках слайда."""
    for shape in _walk(slide.shapes):
        if not shape.has_text_frame:
            continue
        for para in shape.text_frame.paragraphs:
            for run in para.runs:
                if '{{' not in run.text:
                    continue
                text = _TOKEN_RE.sub(
                    lambda m: values.get(m.group(1), ''), run.text)
                _set_run_text(run, text)


def split_municipality(value):
    """(основная часть, пояснение в скобках) для вывода на слайде.

    «г.о.г.Нижний Новгород (административно-территориальное образование
    Кстовский район)» -> («г.Н.Новгород», «(административно-...район)»).
    Значение без скобок целиком идёт в основную часть.
    """
    text = _one_line(value)
    head, sep, tail = text.partition('(')
    main = head.strip()
    note = ('(' + tail).strip() if sep else ''
    if not main and note:
        main, note = note, ''
    return MUNICIPALITY_REPLACEMENTS.get(main, main), note


def _fill_municipality(slide, value):
    """Подставляет муниципалитет: пояснение в скобках — отдельным run 12 пт."""
    main, note = split_municipality(value)
    for shape in _walk(slide.shapes):
        if not shape.has_text_frame:
            continue
        for para in shape.text_frame.paragraphs:
            for run in list(para.runs):
                if MUNICIPALITY_TOKEN not in run.text:
                    continue
                run.text = run.text.replace(MUNICIPALITY_TOKEN, main)
                if not note:
                    continue
                new_r = copy.deepcopy(run._r)
                run._r.addnext(new_r)
                note_run = _Run(new_r, para)
                note_run.text = ' ' + note
                note_run.font.size = MUNICIPALITY_NOTE_SIZE


def _duplicate_slide(prs, source):
    """Копия слайда внутри презентации (фон, фигуры, картинки)."""
    new = prs.slides.add_slide(source.slide_layout)
    for shape in list(new.shapes):
        shape._element.getparent().remove(shape._element)
    relmap = {}
    for rel in source.part.rels.values():
        if rel.reltype.endswith('/image'):
            relmap[rel.rId] = new.part.relate_to(
                rel.target_part, rel.reltype)
    for shape in source.shapes:
        element = copy.deepcopy(shape._element)
        for node in element.iter():
            for attr in (qn('r:embed'), qn('r:link')):
                if node.get(attr) in relmap:
                    node.set(attr, relmap[node.get(attr)])
        new.shapes._spTree.append(element)
    cs_new = new._element.find(qn('p:cSld'))
    bg_old = cs_new.find(qn('p:bg'))
    if bg_old is not None:
        cs_new.remove(bg_old)
    bg_src = source._element.find('.//' + qn('p:bg'))
    if bg_src is not None:
        cs_new.insert(0, copy.deepcopy(bg_src))
    clr_old = new._element.find(qn('p:clrMapOvr'))
    if clr_old is not None:
        new._element.remove(clr_old)
    clr_src = source._element.find(qn('p:clrMapOvr'))
    if clr_src is not None:
        new._element.append(copy.deepcopy(clr_src))
    return new


def _remove_slide(prs, slide):
    sld_ids = prs.slides._sldIdLst
    for sld_id in list(sld_ids):
        if prs.part.related_part(sld_id.rId) is slide.part:
            prs.part.drop_rel(sld_id.rId)
            sld_ids.remove(sld_id)
            return


def engineering_text(status, note):
    text = ENGINEERING_TEXT.get(status or 'unknown',
                                ENGINEERING_TEXT['unknown'])
    note = _one_line(note)
    return '%s %s' % (text, note) if note else text


def site_type_text(code):
    from decks.labels import SITE_TYPE_LABELS
    label = SITE_TYPE_LABELS.get(code or '', '')
    return label.split(' (')[0]


def notes_text(data, service_note):
    """Заметки слайда: служебные сведения (всегда включаются)."""
    rows = (
        ('Функциональное зонирование', data.get('functional_zoning')),
        ('Территориальная зона', data.get('territorial_zone')),
        ('ВРИ', data.get('vri')),
        ('ЗОУИТ', data.get('zouit')),
        ('Описание', data.get('description')),
        ('Название проекта', data.get('project_title')),
        ('Дополнительная строка', data.get('bottom_note')),
        ('Источник данных', data.get('source_note')),
        ('Заметка исполнителя', service_note),
    )
    return '\n'.join('%s: %s' % (label, _s(value))
                     for label, value in rows if _s(value))


def _safe_url(url):
    url = _s(url)
    return url if re.match(r'^https?://\S+$', url, re.I) else ''


def _apply_photo(slide, path):
    from PIL import Image
    pic = _find(slide.shapes, PHOTO_SHAPE)
    with Image.open(path) as image:
        width, height = image.size
    _, rid = slide.part.get_or_add_image_part(path)
    pic._element.blipFill.find(qn('a:blip')).set(qn('r:embed'), rid)
    ratio_img, ratio_box = width / height, pic.width / pic.height
    pic.crop_left = pic.crop_right = pic.crop_top = pic.crop_bottom = 0
    if ratio_img > ratio_box:
        pic.crop_left = pic.crop_right = (1 - ratio_box / ratio_img) / 2
    else:
        pic.crop_top = pic.crop_bottom = (1 - ratio_img / ratio_box) / 2


def _apply_info_link(slide, url):
    pic = _find(slide.shapes, INFO_SHAPE)
    url = _safe_url(url)
    if url:
        pic.click_action.hyperlink.address = url
    else:
        pic._element.getparent().remove(pic._element)


def _site_values(data):
    kind = data.get('object_kind') or 'land'
    is_land = kind == 'land'
    values = {
        'TITLE': _one_line(data.get('title')),
        'AREA_LABEL': AREA_LABEL_LAND if is_land else AREA_LABEL_BUILDING,
        'AREA_VALUE': _one_line(data.get('area_text')),
        'SITE_TYPE': site_type_text(data.get('site_type')),
        'LAND_CATEGORY': _one_line(data.get('land_category')),
        'OBJECT_KIND': OBJECT_KIND_LABELS.get(kind, ''),
        'CADASTRAL': _one_line(data.get('cadastral_numbers')) or 'отсутствует',
        'MUNICIPALITY': _one_line(data.get('municipality')),
        'ADDRESS': _one_line(data.get('address')),
        'OWNERSHIP': _one_line(data.get('ownership_form')),
        'PROVISION': _one_line(data.get('provision_form')),
    }
    for key, token in ENGINEERING_TOKENS:
        values[token] = engineering_text(
            data.get('%s_status' % key), data.get('%s_note' % key))
    return kind, values


def build_presentation(deck, slides, settings, template_path=None,
                       photo_resolver=None) -> bytes:
    """Собирает PPTX подборки и возвращает его байты.

    deck — строка подборки (title_text, title_date); slides — результат
    deck_service.list_slides(); settings — deck_settings (контакты);
    photo_resolver(имя_файла) -> путь или None.
    """
    path = template_path or TEMPLATE_PATH
    if not os.path.isfile(path):
        raise PptxExportError('Не найден шаблон презентации: %s' % path)
    prs = Presentation(path)
    templates = list(prs.slides)
    if len(templates) < 4:
        raise PptxExportError('В шаблоне должно быть 4 слайда')
    title, land, building, contacts = templates[:4]

    _fill_tokens(title, {
        'TITLE_TEXT': _s(deck['title_text']),
        'YEAR': _s(deck['title_date']),
    })
    _fill_tokens(contacts, {
        'PHONE': _s(settings.get('contacts_phone')),
        'EMAIL': _s(settings.get('contacts_email')),
        'SITE': _s(settings.get('contacts_site')),
    })

    site_slides = []
    for view in slides:
        data = view['data']
        kind, values = _site_values(data)
        source = land if kind == 'land' else building
        slide = _duplicate_slide(prs, source)
        _fill_municipality(slide, values.pop('MUNICIPALITY', ''))
        _fill_tokens(slide, values)
        slide.notes_slide.notes_text_frame.text = notes_text(
            data, view.get('service_note'))
        _apply_info_link(slide, data.get('info_url'))
        photo = (photo_resolver(data.get('photo_path'))
                 if photo_resolver and data.get('photo_path') else None)
        if photo and os.path.isfile(photo):
            _apply_photo(slide, photo)
        site_slides.append(slide)

    # Порядок: титул, площадки, контакты; шаблонные слайды земли/здания убираются.
    sld_ids = prs.slides._sldIdLst
    id_of = {prs.part.related_part(s.rId): s for s in sld_ids}
    ordered = [title] + site_slides + [contacts]
    for sld_id in list(sld_ids):
        sld_ids.remove(sld_id)
    for slide in ordered:
        sld_ids.append(id_of[slide.part])
    for slide in (land, building):
        for rel in list(prs.part.rels.values()):
            if rel.target_part is slide.part:
                prs.part.drop_rel(rel.rId)

    out = io.BytesIO()
    prs.save(out)
    return out.getvalue()
