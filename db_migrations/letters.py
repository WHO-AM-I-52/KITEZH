# -*- coding: utf-8 -*-
"""Письма и справочник организаций (ИНН).

Вынесено из migrations.py без изменения кода; все функции принимают conn.
"""


def _migrate_letters_tables(conn):
    """Создаёт таблицы letters/letter_tags/letter_tag_links.
    Порядок: сначала CREATE TABLE (без executor_id),
    потом ALTER TABLE добавляет executor_id если её нет,
    затем создаётся индекс (колонка уже точно есть).
    """
    conn.execute("""
        CREATE TABLE IF NOT EXISTS letters (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            date       TEXT NOT NULL,
            number     TEXT,
            subject    TEXT,
            note       TEXT,
            created_by INTEGER NOT NULL,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS letter_tags (
            id   INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS letter_tag_links (
            letter_id INTEGER NOT NULL,
            tag_id    INTEGER NOT NULL,
            PRIMARY KEY (letter_id, tag_id)
        )
    """)
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_letters_date ON letters(date)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_ltl_letter ON letter_tag_links(letter_id)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_ltl_tag ON letter_tag_links(tag_id)"
    )

    letter_cols = {r[1] for r in conn.execute("PRAGMA table_info(letters)").fetchall()}
    if 'executor_id' not in letter_cols:
        conn.execute("ALTER TABLE letters ADD COLUMN executor_id INTEGER")

    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_letters_executor ON letters(executor_id)"
    )


def _migrate_phonebook_orgs_inn(conn):
    """Добавляет поле inn в phonebook_orgs (fix #sync-fix-3).

    Требуется для дедупликации организаций по ИНН в sync_request_to_phonebook().
    Частичный уникальный индекс (WHERE inn IS NOT NULL) позволяет хранить
    несколько записей без ИНН не нарушая ограничение уникальности.
    """
    # 1. Создаём таблицу если ещё нет (свежая установка)
    conn.executescript("""
CREATE TABLE IF NOT EXISTS phonebook_orgs (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    name    TEXT NOT NULL UNIQUE,
    address TEXT,
    inn     TEXT
);
""")
    # 2. Добавляем колонку если таблица уже была (обновление)
    pbo_cols = {r[1] for r in conn.execute("PRAGMA table_info(phonebook_orgs)").fetchall()}
    if 'inn' not in pbo_cols:
        conn.execute("ALTER TABLE phonebook_orgs ADD COLUMN inn TEXT")

    # 3. Частичный уникальный индекс: NULL не конкурирует между собой
    conn.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS idx_pbo_inn
        ON phonebook_orgs(inn)
        WHERE inn IS NOT NULL
    """)
