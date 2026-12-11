# -*- coding: utf-8 -*-
# decks/investmap_import.py — наполнение библиотеки площадок из отслеживаемых
# карточек Инвестиционной карты РФ.
#
# Источник — только БД Китежа: реестр investmap_rf_monitored_cards и последние
# снимки investmap_rf_card_snapshots. К API функция не обращается.
# Контракт как у library.py: соединение с row_factory = sqlite3.Row,
# commit/rollback выполняет вызывающий код. Весь импорт идёт одной транзакцией:
# если вызывающий код сделает rollback(), не сохранится ни одна карточка.
#
# Правила:
#   * активная карточка без площадки -> новая площадка (версия 1);
#   * карточка снята с мониторинга (в т.ч. по 404) -> площадка деактивируется;
#   * если площадку правил человек (есть версия source='manual'), данные API
#     её не меняют, расхождение только учитывается в отчёте;
#   * деактивированную в библиотеке площадку автоматически не возвращаем;
#   * ссылка «i» (info_url) строится по Global ID при создании площадки;
#     при обновлении версии её не трогаем (человек мог её исправить).

import json

from decks import library
from decks.investmap_mapping import payload_to_version_data

SOURCE = 'investmap'
COMMENT_CREATE = 'Импорт из Инвестиционной карты РФ'
COMMENT_UPDATE = 'Обновление из Инвестиционной карты РФ'

# Карточка площадки на портале invest.gov.ru (значок «i» на слайде).
CARD_URL = ('https://invest.gov.ru/investment-platforms/{}'
            '?type=investment-platform-other&details=1')

# Поля, которые при обновлении версии не трогаем: API их не заполняет;
# info_url строится по Global ID один раз, при создании площадки.
NOT_IMPORTED = ('district_id', 'info_url', 'photo_path',
                'functional_zoning', 'territorial_zone', 'zouit')
IMPORTED_FIELDS = tuple(
    f for f in library.VERSION_FIELDS if f not in NOT_IMPORTED)


def card_url(global_id):
    """Ссылка на карточку по Global ID или None, если id некорректен."""
    try:
        number = int(str(global_id).strip())
    except (TypeError, ValueError):
        return None
    return CARD_URL.format(number) if number > 0 else None


def _blank(value):
    return value is None or value == ''


def _same(current, data) -> bool:
    """Совпадают ли импортируемые поля текущей версии и новых данных."""
    for field in IMPORTED_FIELDS:
        old, new = current[field], data[field]
        if _blank(old) and _blank(new):
            continue
        if old != new:
            return False
    return True


def _has_manual_version(conn, site_id) -> bool:
    row = conn.execute(
        "SELECT 1 FROM site_slide_versions "
        "WHERE site_id=? AND source='manual' LIMIT 1", (site_id,)).fetchone()
    return row is not None


def _mark_version(conn, version_id, snapshot_id):
    conn.execute(
        "UPDATE site_slide_versions SET source=?, source_snapshot_id=? "
        "WHERE id=?", (SOURCE, snapshot_id, version_id))


def _new_report() -> dict:
    return {
        'created': 0,               # новые площадки
        'updated': 0,               # новые версии из API
        'unchanged': 0,
        'deactivated': 0,           # снята с мониторинга -> деактивирована
        'inactive_in_library': 0,   # активна в мониторинге, но выключена у нас
        'changed_in_api_manual': 0,  # API изменился, площадку правил человек
        'no_snapshot': 0,           # в реестре есть, снимка ещё нет
        'errors': [],               # [(global_id, текст)]
    }


def sync_from_investmap(conn, user_id) -> dict:
    """Синхронизирует библиотеку с отслеживаемыми карточками; даёт отчёт."""
    report = _new_report()
    # Без явного BEGIN SAVEPOINT сам открывает транзакцию, а RELEASE
    # внешнего SAVEPOINT её фиксирует: rollback() вызывающего кода уже
    # не отменил бы импортированные карточки.
    if not conn.in_transaction:
        conn.execute('BEGIN')
    cards = conn.execute(
        """SELECT m.global_id AS global_id, m.is_active AS is_active,
                  s.id AS snapshot_id, s.payload_json AS payload_json,
                  s.fetched_at_utc AS fetched_at
           FROM investmap_rf_monitored_cards m
           LEFT JOIN investmap_rf_card_snapshots s
             ON s.id = (SELECT MAX(id) FROM investmap_rf_card_snapshots
                        WHERE global_id = m.global_id)
           ORDER BY m.global_id""").fetchall()
    sites = {
        row['source_global_id']: row for row in conn.execute(
            "SELECT id, is_active, source_global_id FROM site_slides "
            "WHERE source_global_id IS NOT NULL")
    }
    for card in cards:
        global_id = card['global_id']
        conn.execute('SAVEPOINT investmap_card')
        try:
            _sync_card(conn, card, sites.get(global_id), user_id, report)
        except Exception as exc:  # одна плохая карточка не рушит весь импорт
            conn.execute('ROLLBACK TO investmap_card')
            report['errors'].append((global_id, str(exc)))
        finally:
            conn.execute('RELEASE investmap_card')
    return report


def _sync_card(conn, card, site, user_id, report):
    global_id = card['global_id']
    if not card['is_active']:
        if site is not None and site['is_active']:
            library.set_active(conn, site['id'], False)
            report['deactivated'] += 1
        return
    if card['payload_json'] is None:
        report['no_snapshot'] += 1
        return
    data = payload_to_version_data(
        json.loads(card['payload_json']), card['fetched_at'])

    if site is None:
        data['info_url'] = card_url(global_id)
        site_id, version_id = library.create_site(
            conn, data, user_id, COMMENT_CREATE)
        conn.execute(
            "UPDATE site_slides SET source_global_id=? WHERE id=?",
            (global_id, site_id))
        _mark_version(conn, version_id, card['snapshot_id'])
        report['created'] += 1
        return
    if not site['is_active']:
        report['inactive_in_library'] += 1
        return
    current = library.get_site(conn, site['id'])
    if _same(current, data):
        report['unchanged'] += 1
        return
    if _has_manual_version(conn, site['id']):
        report['changed_in_api_manual'] += 1
        return
    version_id = library.add_version(
        conn, site['id'], {f: data[f] for f in IMPORTED_FIELDS},
        user_id, COMMENT_UPDATE)
    _mark_version(conn, version_id, card['snapshot_id'])
    report['updated'] += 1
