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

import sqlite3

from db import DB_PATH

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


def migrate_decks():
    # Для _startup(): собственное соединение, закрывается здесь.
    conn = sqlite3.connect(DB_PATH, timeout=15)
    try:
        ensure_schema(conn)
        conn.commit()
    finally:
        conn.close()
