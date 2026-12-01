# -*- coding: utf-8 -*-
# decks/deck_service.py — подборка площадок для обращения (без Flask).
#
# Контракт как у library.py: функции получают conn (sqlite3,
# row_factory = sqlite3.Row); commit/rollback выполняет вызывающий код.
#
# Подборка (request_decks) принадлежит одному обращению. Слайд (deck_slides)
# ссылается на площадку и на ту версию, которая была текущей при добавлении.
# Правки слайда хранятся в data_json отдельно от библиотеки:
#   {"fields": {поле: значение}, "extra": {"bottom_note": ..., "project_title": ...}}
# fields — только отличия от версии площадки; extra — тексты слайда, которых
# нет в библиотеке (строка внизу справа и название проекта в сером блоке).

import json
import sqlite3
from datetime import datetime, timedelta, timezone

from decks import library

MSK = timezone(timedelta(hours=3))
STATUS_DRAFT = 'draft'

# Поля слайда, которые можно править в подборке. Фото, район и числовая
# площадка в гектарах на слайд не выводятся и в подборке не правятся.
SLIDE_FIELDS = tuple(
    f for f in library.VERSION_FIELDS
    if f not in ('photo_path', 'district_id', 'area_ha'))
EXTRA_FIELDS = ('bottom_note', 'project_title')

_UNSET = object()


class DeckError(ValueError):
    """Ошибка данных или операции подборки; текст показывается пользователю."""


def _now() -> str:
    return datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S')


def _text(value):
    return (str(value).strip() if value is not None else '') or None


def _clean_field(field, value):
    """Значение поля слайда приводится так же, как в библиотеке."""
    if field == 'object_kind':
        value = _text(value) or library.DEFAULT_OBJECT_KIND
        if value not in library.OBJECT_KINDS:
            raise DeckError('Некорректный вид объекта')
        return value
    if field.endswith('_status') and field[:-7] in library.ENGINEERING_KEYS:
        value = _text(value) or 'unknown'
        if value not in library.ENGINEERING_STATUSES:
            raise DeckError('Некорректный статус инженерного обеспечения')
        return value
    value = _text(value)
    if field == 'title' and not value:
        raise DeckError('Укажите название площадки')
    return value


def _parse(data_json) -> dict:
    try:
        data = json.loads(data_json) if data_json else {}
    except ValueError:
        data = {}
    if not isinstance(data, dict):
        data = {}
    fields = data.get('fields')
    extra = data.get('extra')
    return {
        'fields': {k: v for k, v in (fields or {}).items() if k in SLIDE_FIELDS}
        if isinstance(fields, dict) else {},
        'extra': {k: v for k, v in (extra or {}).items() if k in EXTRA_FIELDS}
        if isinstance(extra, dict) else {},
    }


def _dump(fields: dict, extra: dict):
    fields = {k: v for k, v in fields.items()}
    extra = {k: v for k, v in extra.items() if v}
    if not fields and not extra:
        return None
    return json.dumps({'fields': fields, 'extra': extra}, ensure_ascii=False)


# ─── Подборка ───────────────────────────────────────────────────────────────────────────────────────

def build_title_text(req) -> str:
    """Текст титульного слайда: название проекта и заявитель (по образцу)."""
    keys = req.keys()
    project = _text(req['project_name']) if 'project_name' in keys else None
    applicant = None
    for key in ('applicant_short_name', 'applicant_full_name'):
        if key in keys and _text(req[key]):
            applicant = _text(req[key])
            break
    return '\n'.join(p for p in (project, applicant) if p)


def build_title_date(req) -> str:
    """Год на титульном слайде: по дате обращения, иначе текущий (МСК)."""
    raw = ''
    if 'request_date' in req.keys():
        raw = (req['request_date'] or '')[:4]
    if len(raw) == 4 and raw.isdigit():
        return raw
    return str(datetime.now(MSK).year)


def get_deck(conn, request_id: int):
    return conn.execute(
        "SELECT * FROM request_decks WHERE request_id=?", (request_id,)
    ).fetchone()


def ensure_deck(conn, request_id: int, user_id: int):
    """Подборка обращения; создаётся при первом обращении к ней."""
    deck = get_deck(conn, request_id)
    if deck is not None:
        return deck
    req = conn.execute(
        "SELECT * FROM requests WHERE id=?", (request_id,)).fetchone()
    if req is None:
        raise DeckError('Обращение не найдено')
    conn.execute(
        "INSERT INTO request_decks (request_id, status, title_text, title_date, "
        "created_by, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (request_id, STATUS_DRAFT, build_title_text(req) or None,
         build_title_date(req), user_id, _now(), _now()))
    return get_deck(conn, request_id)


def _touch(conn, deck_id):
    conn.execute(
        "UPDATE request_decks SET updated_at=? WHERE id=?", (_now(), deck_id))


def update_title(conn, deck_id: int, title_text, title_date):
    conn.execute(
        "UPDATE request_decks SET title_text=?, title_date=? WHERE id=?",
        (_text(title_text), _text(title_date), deck_id))
    _touch(conn, deck_id)


def get_settings(conn) -> dict:
    """Настройки подборки: заголовок, регион и контакты КРНО."""
    return {r['key']: r['value'] for r in conn.execute(
        "SELECT key, value FROM deck_settings")}


# ─── Слайды ──────────────────────────────────────────────────────────────────────────────

def _slide_row(conn, slide_id):
    row = conn.execute(
        "SELECT * FROM deck_slides WHERE id=?", (slide_id,)).fetchone()
    if row is None:
        raise DeckError('Слайд не найден')
    return row


def _renumber(conn, deck_id, ordered_ids):
    for number, slide_id in enumerate(ordered_ids, start=1):
        conn.execute(
            "UPDATE deck_slides SET slide_order=? WHERE id=?",
            (number, slide_id))


def _ordered_ids(conn, deck_id):
    return [r['id'] for r in conn.execute(
        "SELECT id FROM deck_slides WHERE deck_id=? "
        "ORDER BY slide_order, id", (deck_id,))]


def add_site(conn, deck_id: int, site_id: int, user_id: int) -> int:
    """Добавляет площадку в конец подборки (текущая версия на сейчас)."""
    site = conn.execute(
        "SELECT id, is_active, current_version_id FROM site_slides WHERE id=?",
        (site_id,)).fetchone()
    if site is None:
        raise DeckError('Площадка не найдена')
    if not site['is_active']:
        raise DeckError('Площадка деактивирована в библиотеке')
    order = conn.execute(
        "SELECT COALESCE(MAX(slide_order), 0) + 1 FROM deck_slides "
        "WHERE deck_id=?", (deck_id,)).fetchone()[0]
    try:
        cur = conn.execute(
            "INSERT INTO deck_slides (deck_id, slide_order, site_id, version_id, "
            "data_json, is_modified, added_by, added_at) "
            "VALUES (?, ?, ?, ?, NULL, 0, ?, ?)",
            (deck_id, order, site_id, site['current_version_id'], user_id,
             _now()))
    except sqlite3.IntegrityError:
        raise DeckError('Площадка уже есть в подборке')
    _touch(conn, deck_id)
    return cur.lastrowid


def remove_slide(conn, slide_id: int):
    slide = _slide_row(conn, slide_id)
    conn.execute("DELETE FROM deck_slides WHERE id=?", (slide_id,))
    _renumber(conn, slide['deck_id'], _ordered_ids(conn, slide['deck_id']))
    _touch(conn, slide['deck_id'])


def move_slide(conn, slide_id: int, delta: int):
    """Сдвигает слайд на delta позиций (-1 вверх, +1 вниз) в пределах подборки."""
    slide = _slide_row(conn, slide_id)
    ids = _ordered_ids(conn, slide['deck_id'])
    index = ids.index(slide_id)
    target = max(0, min(len(ids) - 1, index + int(delta)))
    if target != index:
        ids.insert(target, ids.pop(index))
    _renumber(conn, slide['deck_id'], ids)
    _touch(conn, slide['deck_id'])


def update_slide(conn, slide_id: int, changes=None, extra=None,
                 service_note=_UNSET):
    """Правки слайда: только отличия от версии площадки (fields) и тексты
    слайда (extra). Значение, совпавшее с версией, снимает правку поля."""
    slide = _slide_row(conn, slide_id)
    base = library.get_version(conn, slide['version_id'])
    parsed = _parse(slide['data_json'])
    fields, extras = parsed['fields'], parsed['extra']

    for field, value in (changes or {}).items():
        if field not in SLIDE_FIELDS:
            raise DeckError('Поле «%s» нельзя править в подборке' % field)
        cleaned = _clean_field(field, value)
        if cleaned == base[field]:
            fields.pop(field, None)
        else:
            fields[field] = cleaned
    for key, value in (extra or {}).items():
        if key not in EXTRA_FIELDS:
            raise DeckError('Неизвестное поле слайда «%s»' % key)
        cleaned = _text(value)
        if cleaned:
            extras[key] = cleaned
        else:
            extras.pop(key, None)

    sets, params = ["data_json=?", "is_modified=?"], [
        _dump(fields, extras), 1 if fields else 0]
    if service_note is not _UNSET:
        sets.append("service_note=?")
        params.append(_text(service_note))
    params.append(slide_id)
    conn.execute(
        "UPDATE deck_slides SET %s WHERE id=?" % ', '.join(sets), params)
    _touch(conn, slide['deck_id'])


def reset_slide(conn, slide_id: int):
    """Снимает правки полей (тексты слайда и заметка остаются)."""
    slide = _slide_row(conn, slide_id)
    parsed = _parse(slide['data_json'])
    conn.execute(
        "UPDATE deck_slides SET data_json=?, is_modified=0 WHERE id=?",
        (_dump({}, parsed['extra']), slide_id))
    _touch(conn, slide['deck_id'])


def refresh_slide_version(conn, slide_id: int) -> bool:
    """Переводит слайд на текущую версию площадки. Правки, совпавшие с новой
    версией, снимаются; остальные сохраняются. True, если версия сменилась."""
    slide = _slide_row(conn, slide_id)
    site = conn.execute(
        "SELECT current_version_id FROM site_slides WHERE id=?",
        (slide['site_id'],)).fetchone()
    if site is None or site['current_version_id'] == slide['version_id']:
        return False
    new_base = library.get_version(conn, site['current_version_id'])
    parsed = _parse(slide['data_json'])
    fields = {f: v for f, v in parsed['fields'].items() if v != new_base[f]}
    conn.execute(
        "UPDATE deck_slides SET version_id=?, data_json=?, is_modified=? "
        "WHERE id=?",
        (site['current_version_id'], _dump(fields, parsed['extra']),
         1 if fields else 0, slide_id))
    _touch(conn, slide['deck_id'])
    return True


def _slide_view(conn, slide, site) -> dict:
    base = library.get_version(conn, slide['version_id'])
    parsed = _parse(slide['data_json'])
    data = {f: base[f] for f in library.VERSION_FIELDS}
    data.update(parsed['fields'])
    data['bottom_note'] = parsed['extra'].get('bottom_note')
    data['project_title'] = parsed['extra'].get('project_title')
    return {
        'id': slide['id'], 'deck_id': slide['deck_id'],
        'slide_order': slide['slide_order'], 'site_id': slide['site_id'],
        'version_id': slide['version_id'], 'version_no': base['version_no'],
        'service_note': slide['service_note'],
        'is_modified': bool(slide['is_modified']),
        'site_active': bool(site['is_active']) if site else False,
        'has_newer_version': bool(
            site and site['current_version_id'] != slide['version_id']),
        'overrides': parsed['fields'],
        'extra': parsed['extra'],
        'base': {f: base[f] for f in library.VERSION_FIELDS},
        'data': data,
    }


def list_slides(conn, deck_id: int) -> list:
    """Слайды подборки по порядку: итоговые данные, правки и пометки."""
    slides = conn.execute(
        "SELECT * FROM deck_slides WHERE deck_id=? "
        "ORDER BY slide_order, id", (deck_id,)).fetchall()
    result = []
    for slide in slides:
        site = conn.execute(
            "SELECT is_active, current_version_id FROM site_slides WHERE id=?",
            (slide['site_id'],)).fetchone()
        result.append(_slide_view(conn, slide, site))
    return result
