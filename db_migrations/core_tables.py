# -*- coding: utf-8 -*-
"""Таблицы и колонки ядра: requests, users, классификаторы, районы, цепочка проверки, разделы формы.

Вынесено из migrations.py без изменения кода; все функции принимают conn.
"""

import json

from spravochnik import DISTRICTS_DEFAULT


# ──────────────────────────────────────────────────────────────────────────────────
# НОВЫЕ КОЛОНКИ requests (#53)
# ──────────────────────────────────────────────────────────────────────────────────
_NEW_REQUEST_COLS = [
    ('registered_at',                'TEXT'),
    ('review_days',                  'INTEGER'),
    ('review_deadline',              'TEXT'),
    ('responsible_id',               'INTEGER'),
    ('responsible_not_in_system',    'INTEGER DEFAULT 0'),
    ('responsible_name_external',    'TEXT'),
    ('reviewer_id',                  'INTEGER'),
    ('reviewer_not_in_system',       'INTEGER DEFAULT 0'),
    ('reviewer_name_external',       'TEXT'),
    ('reviewer_decision',            'TEXT'),
    ('reviewer_comment',             'TEXT'),
    ('reviewer_decision_at',         'TEXT'),
    ('sent_to_applicant_at',         'TEXT'),
    ('send_method',                  'TEXT'),
    ('applicant_feedback',           'TEXT'),
    ('applicant_feedback_at',        'TEXT'),
]


def _migrate_request_cols(conn):
    cols = {r[1] for r in conn.execute("PRAGMA table_info(requests)").fetchall()}
    for col, typ in _NEW_REQUEST_COLS:
        if col not in cols:
            conn.execute(f"ALTER TABLE requests ADD COLUMN {col} {typ}")


def _migrate_users_cols(conn):
    user_cols = {r[1] for r in conn.execute("PRAGMA table_info(users)").fetchall()}
    for col in [
        'can_create', 'can_edit_others', 'can_confirm', 'can_delete',
        'can_rollback', 'can_export', 'can_export_full', 'can_import_full',
        'can_classifiers', 'can_users', 'can_view_all',
        'can_view_investmap', 'can_view_investmap_dashboard',
        'can_view_investmap_analysis',
        'can_view_phonebook', 'can_investmap_rules',
        'can_refresh_investmap_rf_cards',
        'can_view_investmap_updates',
        'can_manage_investmap_updates',
        'can_view_contracts', 'can_edit_contracts',
        'can_view_all_contracts', 'can_manage_contracts',
        'can_contract_payments', 'can_contract_settings',
    ]:
        if col not in user_cols:
            conn.execute(f"ALTER TABLE users ADD COLUMN {col} INTEGER DEFAULT 0")
    if 'must_change_password' not in user_cols:
        conn.execute("ALTER TABLE users ADD COLUMN must_change_password INTEGER DEFAULT 0")
    for col, definition in [
        ('email',               'TEXT DEFAULT NULL'),
        ('theme',               "TEXT DEFAULT 'light'"),
        ('email_notifications', 'INTEGER DEFAULT 0'),
        ('is_active',           'INTEGER NOT NULL DEFAULT 1'),
    ]:
        if col not in user_cols:
            conn.execute(f"ALTER TABLE users ADD COLUMN {col} {definition}")


def _migrate_classifiers_tables(conn):
    conn.executescript("""
CREATE TABLE IF NOT EXISTS subject_types (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL UNIQUE,
    reg_prefix TEXT
);
CREATE TABLE IF NOT EXISTS result_types (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    name      TEXT NOT NULL UNIQUE,
    color_hex TEXT DEFAULT 'FFFFFF'
);
""")


def _migrate_districts_table(conn):
    conn.executescript("""
CREATE TABLE IF NOT EXISTS districts (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    name      TEXT NOT NULL UNIQUE,
    is_active INTEGER NOT NULL DEFAULT 1,
    sort_order INTEGER DEFAULT 0
);
""")
    if not conn.execute("SELECT id FROM districts LIMIT 1").fetchone():
        for i, name in enumerate(DISTRICTS_DEFAULT):
            conn.execute(
                "INSERT OR IGNORE INTO districts (name, is_active, sort_order) VALUES (?,1,?)",
                (name, i)
            )


def _migrate_review_chain_table(conn):
    conn.executescript("""
CREATE TABLE IF NOT EXISTS review_chain (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    request_id    INTEGER NOT NULL,
    step_order    INTEGER NOT NULL DEFAULT 0,
    user_id       INTEGER,
    external_name TEXT,
    decision      TEXT,
    comment       TEXT,
    decided_at    TEXT,
    created_at    TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_rc_request ON review_chain(request_id);
""")


# ──────────────────────────────────────────────────────────────────────────────────
# feat #95 — Умный справочник предметов обращения
# ──────────────────────────────────────────────────────────────────────────────────

# Матрица видимости секций по умолчанию для 7 стандартных предметов.
# Ключи совпадают с data-section-key в шаблонах формы.
_SUBJECT_SECTIONS_DEFAULT = {
    # prefix → {"show": [...], "require": [...]}
    "ПЗУ":  {"show": ["project", "location", "site", "engineering", "transport", "investments"], "require": []},
    "ПМП":  {"show": ["project", "investments"], "require": []},
    "ПЗ":   {"show": ["project", "location", "building", "investments"], "require": []},
    "К":    {"show": ["appeal_text"], "require": ["appeal_text"]},
    "ПВ":   {"show": ["location", "appeal_text"], "require": []},
    "ПРС":  {"show": ["location", "site", "appeal_text"], "require": []},
}


# Начальное наполнение системной таблицы form_sections
_FORM_SECTIONS_SEED = [
    ("project",      "Проект",                       "Название, ОКВЭД проекта",                     1),
    ("location",     "Локация",                      "Район НО, адрес",                             2),
    ("site",         "Участок / Площадка",           "Кадастровый номер, площадь з/у",              3),
    ("building",     "Здание / Помещение",           "Площадь, тип помещения",                      4),
    ("engineering",  "Инженерная инфраструктура",    "Электричество, газ, вода, теплоснабжение",    5),
    ("transport",    "Транспортная доступность",     "Дороги, ж/д, аэропорт",                       6),
    ("investments",  "Инвестиции",                   "Объём инвестиций, рабочие места",             7),
    ("appeal_text",  "Суть обращения",               "Текстовое описание проблемы или вопроса",     8),
]


    
def _migrate_form_sections(conn):
    """feat #95 — системная таблица form_sections и расширение subject_types/requests."""

    # 1. Создать таблицу form_sections
    conn.executescript("""
CREATE TABLE IF NOT EXISTS form_sections (
    key         TEXT PRIMARY KEY,
    label       TEXT NOT NULL,
    description TEXT,
    sort_order  INTEGER DEFAULT 0
);
""")

    # 2. Наполнить form_sections начальными значениями (только если пусто)
    if not conn.execute("SELECT key FROM form_sections LIMIT 1").fetchone():
        conn.executemany(
            "INSERT OR IGNORE INTO form_sections (key, label, description, sort_order) VALUES (?,?,?,?)",
            _FORM_SECTIONS_SEED
        )

    # 3. Добавить sections_config в subject_types
    st_cols = {r[1] for r in conn.execute("PRAGMA table_info(subject_types)").fetchall()}
    if 'sections_config' not in st_cols:
        conn.execute("ALTER TABLE subject_types ADD COLUMN sections_config TEXT DEFAULT '{}'")

    # 4. Добавить appeal_text в requests
    req_cols = {r[1] for r in conn.execute("PRAGMA table_info(requests)").fetchall()}
    if 'appeal_text' not in req_cols:
        conn.execute("ALTER TABLE requests ADD COLUMN appeal_text TEXT")

    # 5. Проставить sections_config для существующих предметов у которых он ещё пустой/NULL
    #    Матрица: сопоставляем по reg_prefix (или по вхождению префикса в name).
    rows = conn.execute("SELECT id, name, reg_prefix, sections_config FROM subject_types").fetchall()
    for row in rows:
        sid, name, prefix, cfg_raw = row[0], row[1], row[2], row[3]
        # Пропускаем, если уже настроен (не NULL и не пустой объект)
        try:
            existing = json.loads(cfg_raw) if cfg_raw else {}
            if existing.get("show"):
                continue
        except Exception:
            pass

        # Ищем подходящую матрицу: сначала по reg_prefix, потом по вхождению в name
        matched_cfg = None
        if prefix and prefix in _SUBJECT_SECTIONS_DEFAULT:
            matched_cfg = _SUBJECT_SECTIONS_DEFAULT[prefix]
        else:
            for key in _SUBJECT_SECTIONS_DEFAULT:
                if key in (name or ""):
                    matched_cfg = _SUBJECT_SECTIONS_DEFAULT[key]
                    break

        if matched_cfg:
            conn.execute(
                "UPDATE subject_types SET sections_config=? WHERE id=?",
                (json.dumps(matched_cfg, ensure_ascii=False), sid)
            )
