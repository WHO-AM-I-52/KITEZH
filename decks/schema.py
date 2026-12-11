# decks/schema.py — схема БД модуля «Подборки площадок».
#
# PRAGMA foreign_keys в get_db() выключен (проверено: 0), поэтому каскадное
# удаление для подборок реализовано триггерами, а не через ON DELETE CASCADE.
# Площадки и их версии не удаляются, а деактивируются (is_active = 0).
#
# Импорт из Инвестиционной карты РФ:
#   site_slides.source_global_id          — Global ID карточки (уникален);
#   site_slide_versions.source            — 'manual' (правка человека, по
#                                           умолчанию) или 'investmap';
#   site_slide_versions.source_snapshot_id — id снимка API, из которого
#                                           создана версия.
# Вид объекта:
#   site_slide_versions.object_kind       — 'land' (по умолчанию), 'building'
#                                           или 'room'; от него зависит шаблон
#                                           слайда.
# Колонки добавляются в уже существующие таблицы через ALTER TABLE.
#
# Разовые миграции данных (флаги в deck_settings):
#   * знак «~» перед числом в площади у старых записей — см.
#     _migrate_area_tilde();
#   * ссылка «i» (info_url) у площадок из Инвесткарты РФ — см.
#     _migrate_investmap_info_url().

import json
import logging
import sqlite3

from db import DB_PATH

log = logging.getLogger(__name__)

_SCHEMA = '''
CREATE TABLE IF NOT EXISTS site_slides (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    current_version_id INTEGER,
    is_active          INTEGER NOT NULL DEFAULT 1,
    created_by         INTEGER,
    created_at         TEXT DEFAULT CURRENT_TIMESTAMP,
    source_global_id   INTEGER
);
CREATE TABLE IF NOT EXISTS site_slide_versions (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    site_id            INTEGER NOT NULL REFERENCES site_slides(id),
    version_no         INTEGER NOT NULL,
    title              TEXT NOT NULL,
    address            TEXT,
    municipality       TEXT,
    district_id        INTEGER REFERENCES districts(id),
    area_ha            REAL,
    area_text          TEXT,
    site_type          TEXT,
    ownership_form     TEXT,
    provision_form     TEXT,
    land_category      TEXT,
    cadastral_numbers  TEXT,
    electricity_status TEXT NOT NULL DEFAULT 'unknown',
    electricity_note   TEXT,
    gas_status         TEXT NOT NULL DEFAULT 'unknown',
    gas_note           TEXT,
    water_status       TEXT NOT NULL DEFAULT 'unknown',
    water_note         TEXT,
    sewage_status      TEXT NOT NULL DEFAULT 'unknown',
    sewage_note        TEXT,
    functional_zoning  TEXT,
    territorial_zone   TEXT,
    vri                TEXT,
    zouit              TEXT,
    description        TEXT,
    info_url           TEXT,
    photo_path         TEXT,
    source_note        TEXT,
    change_comment     TEXT,
    created_by         INTEGER,
    created_at         TEXT DEFAULT CURRENT_TIMESTAMP,
    source             TEXT NOT NULL DEFAULT 'manual',
    source_snapshot_id INTEGER,
    object_kind        TEXT NOT NULL DEFAULT 'land'
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_ssv_site_ver
    ON site_slide_versions(site_id, version_no);
CREATE INDEX IF NOT EXISTS idx_ssv_district ON site_slide_versions(district_id);
CREATE INDEX IF NOT EXISTS idx_ssv_type     ON site_slide_versions(site_type);
CREATE TABLE IF NOT EXISTS request_decks (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    request_id  INTEGER NOT NULL UNIQUE REFERENCES requests(id),
    status      TEXT NOT NULL DEFAULT 'draft',
    title_text  TEXT,
    title_date  TEXT,
    created_by  INTEGER,
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at  TEXT
);
CREATE TABLE IF NOT EXISTS deck_slides (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    deck_id      INTEGER NOT NULL REFERENCES request_decks(id),
    slide_order  INTEGER NOT NULL DEFAULT 0,
    site_id      INTEGER NOT NULL REFERENCES site_slides(id),
    version_id   INTEGER NOT NULL REFERENCES site_slide_versions(id),
    data_json    TEXT,
    is_modified  INTEGER NOT NULL DEFAULT 0,
    service_note TEXT,
    added_by     INTEGER,
    added_at     TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_ds_deck_site ON deck_slides(deck_id, site_id);
CREATE INDEX IF NOT EXISTS idx_ds_deck ON deck_slides(deck_id, slide_order);
CREATE TABLE IF NOT EXISTS deck_settings (
    key   TEXT PRIMARY KEY,
    value TEXT
);
CREATE TRIGGER IF NOT EXISTS trg_decks_request_delete
AFTER DELETE ON requests
BEGIN
    DELETE FROM request_decks WHERE request_id = OLD.id;
END;
CREATE TRIGGER IF NOT EXISTS trg_decks_deck_delete
AFTER DELETE ON request_decks
BEGIN
    DELETE FROM deck_slides WHERE deck_id = OLD.id;
END;
'''

# Колонки, добавленные после первого выпуска схемы: (таблица, колонка, тип).
_ADDED_COLUMNS = (
    ('site_slides', 'source_global_id', 'INTEGER'),
    ('site_slide_versions', 'source', "TEXT NOT NULL DEFAULT 'manual'"),
    ('site_slide_versions', 'source_snapshot_id', 'INTEGER'),
    ('site_slide_versions', 'object_kind', "TEXT NOT NULL DEFAULT 'land'"),
)

_DEFAULT_SETTINGS = [
    ('title_heading',  'ИНВЕСТИЦИОННЫЕ ПЛОЩАДКИ'),
    ('title_region',   'НИЖЕГОРОДСКАЯ ОБЛАСТЬ'),
    ('contacts_phone', '+7 (831) 469-03-60'),
    ('contacts_email', 'krno@nn-invest.ru'),
    ('contacts_site',  'www.nn-invest.ru'),
]

# Ключ в deck_settings: разовая миграция «~» в площади уже выполнена.
_AREA_TILDE_FLAG = 'migration_area_tilde'
# Ключ в deck_settings: разовая миграция ссылки «i» уже выполнена.
_INFO_URL_FLAG = 'migration_investmap_info_url'


def _add_missing_columns(conn):
    # CREATE TABLE IF NOT EXISTS не меняет существующие таблицы.
    for table, column, definition in _ADDED_COLUMNS:
        existing = {row[1] for row in conn.execute(f'PRAGMA table_info({table})')}
        if column not in existing:
            conn.execute(f'ALTER TABLE {table} ADD COLUMN {column} {definition}')
    # Индекс создаётся после ALTER: на старой таблице колонки ещё нет.
    conn.execute(
        'CREATE UNIQUE INDEX IF NOT EXISTS idx_ss_source_gid '
        'ON site_slides(source_global_id) WHERE source_global_id IS NOT NULL')


def ensure_schema(conn):
    # Создаёт таблицы модуля. Соединение закрывает вызывающий код.
    conn.executescript(_SCHEMA)
    _add_missing_columns(conn)
    conn.executemany(
        'INSERT OR IGNORE INTO deck_settings (key, value) VALUES (?, ?)',
        _DEFAULT_SETTINGS,
    )


def _migrate_area_tilde(conn):
    """Разовое исправление старых записей: «~» перед числом в площади.

    1) site_slide_versions.area_text приводится к виду «~ 3,86 Га»; если текст
       пуст, а area_ha задан, текст строится из area_ha.
    2) В правках слайдов (deck_slides.data_json, fields.area_text) значение
       нормализуется; правка, совпавшая с версией, снимается, is_modified
       пересчитывается.
    Выполняется один раз (флаг в deck_settings); повторный вызов ничего не
    меняет. commit/rollback выполняет вызывающий код. Возвращает число
    изменённых версий и слайдов.
    """
    from decks import library
    from decks.investmap_mapping import format_number

    flag = conn.execute(
        'SELECT 1 FROM deck_settings WHERE key=?', (_AREA_TILDE_FLAG,)
    ).fetchone()
    if flag is not None:
        return 0

    changed = 0
    versions = conn.execute(
        'SELECT id, area_text, area_ha FROM site_slide_versions').fetchall()
    for version_id, area_text, area_ha in versions:
        new_text = library.normalize_area_text(area_text)
        if new_text is None and area_ha is not None:
            new_text = '~ ' + format_number(area_ha, True) + ' Га'
        if new_text != area_text:
            conn.execute(
                'UPDATE site_slide_versions SET area_text=? WHERE id=?',
                (new_text, version_id))
            changed += 1

    slides = conn.execute(
        'SELECT s.id, s.data_json, v.area_text FROM deck_slides s '
        'JOIN site_slide_versions v ON v.id = s.version_id '
        'WHERE s.data_json IS NOT NULL').fetchall()
    for slide_id, data_json, base_text in slides:
        try:
            data = json.loads(data_json)
        except ValueError:
            continue
        if not isinstance(data, dict):
            continue
        fields = data.get('fields')
        if not isinstance(fields, dict) or 'area_text' not in fields:
            continue
        old = fields['area_text']
        new = library.normalize_area_text(old)
        if new == base_text:
            del fields['area_text']
        elif new != old:
            fields['area_text'] = new
        else:
            continue
        extra = data.get('extra')
        if not isinstance(extra, dict):
            extra = {}
        dumped = (json.dumps({'fields': fields, 'extra': extra},
                             ensure_ascii=False)
                  if fields or extra else None)
        conn.execute(
            'UPDATE deck_slides SET data_json=?, is_modified=? WHERE id=?',
            (dumped, 1 if fields else 0, slide_id))
        changed += 1

    conn.execute(
        'INSERT OR REPLACE INTO deck_settings (key, value) VALUES (?, ?)',
        (_AREA_TILDE_FLAG, str(changed)))
    return changed


def _migrate_investmap_info_url(conn):
    """Разовое заполнение ссылки «i» у площадок из Инвесткарты РФ.

    У каждой площадки с source_global_id во всех версиях с пустой info_url
    ставится ссылка на карточку по Global ID. Заполненные ссылки не
    меняются, площадки без source_global_id не затрагиваются, новые версии
    не создаются. Выполняется один раз (флаг в deck_settings); повторный
    вызов ничего не меняет. commit/rollback выполняет вызывающий код.
    Возвращает число изменённых версий.
    """
    from decks.investmap_import import card_url

    flag = conn.execute(
        'SELECT 1 FROM deck_settings WHERE key=?', (_INFO_URL_FLAG,)
    ).fetchone()
    if flag is not None:
        return 0

    changed = 0
    sites = conn.execute(
        'SELECT id, source_global_id FROM site_slides '
        'WHERE source_global_id IS NOT NULL').fetchall()
    for site_id, global_id in sites:
        url = card_url(global_id)
        if url is None:
            continue
        cur = conn.execute(
            'UPDATE site_slide_versions SET info_url=? WHERE site_id=? '
            "AND (info_url IS NULL OR TRIM(info_url) = '')",
            (url, site_id))
        changed += cur.rowcount

    conn.execute(
        'INSERT OR REPLACE INTO deck_settings (key, value) VALUES (?, ?)',
        (_INFO_URL_FLAG, str(changed)))
    return changed


def migrate_decks():
    # Для _startup(): собственное соединение, закрывается здесь.
    conn = sqlite3.connect(DB_PATH, timeout=15)
    try:
        ensure_schema(conn)
        conn.commit()
        try:
            changed = _migrate_area_tilde(conn)
            conn.commit()
            if changed:
                log.info('decks: «~» в площади добавлен в %s записях', changed)
        except Exception:
            conn.rollback()
            log.exception('decks: миграция «~» в площади не выполнена')
        try:
            changed = _migrate_investmap_info_url(conn)
            conn.commit()
            if changed:
                log.info('decks: ссылка «i» добавлена в %s версиях площадок',
                         changed)
        except Exception:
            conn.rollback()
            log.exception('decks: миграция ссылки «i» не выполнена')
    finally:
        conn.close()
