# -*- coding: utf-8 -*-
"""Задачи, комментарии к задачам и предложения.

Вынесено из migrations.py без изменения кода; все функции принимают conn.
"""


def _migrate_tasks_tables(conn):
    """Создаёт таблицы tasks и task_assignees если их нет."""
    conn.executescript("""
CREATE TABLE IF NOT EXISTS tasks (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    title            TEXT NOT NULL,
    description      TEXT,
    source           TEXT,
    deadline         TEXT,
    status           TEXT NOT NULL DEFAULT 'new',
    result           TEXT,
    created_by       INTEGER NOT NULL,
    created_at       TEXT DEFAULT CURRENT_TIMESTAMP,
    closed_at        TEXT,
    revision_comment TEXT
);
CREATE INDEX IF NOT EXISTS idx_tasks_status     ON tasks(status);
CREATE INDEX IF NOT EXISTS idx_tasks_created_by ON tasks(created_by);
CREATE TABLE IF NOT EXISTS task_assignees (
    task_id     INTEGER NOT NULL,
    user_id     INTEGER NOT NULL,
    assigned_at TEXT DEFAULT CURRENT_TIMESTAMP,
    assigned_by INTEGER,
    PRIMARY KEY (task_id, user_id)
);
CREATE INDEX IF NOT EXISTS idx_ta_task ON task_assignees(task_id);
CREATE INDEX IF NOT EXISTS idx_ta_user ON task_assignees(user_id);
""")
    task_cols = {r[1] for r in conn.execute("PRAGMA table_info(tasks)").fetchall()}
    if 'revision_comment' not in task_cols:
        conn.execute("ALTER TABLE tasks ADD COLUMN revision_comment TEXT")


def _migrate_task_comments_table(conn):
    """Создаёт таблицу task_comments для истории и комментариев к задачам.

    event_type:
        'comment'        — обычный комментарий пользователя
        'status_change'  — автособытие при смене статуса
        'review_submit'  — итоговый комментарий при переводе на проверку
        'revision'       — комментарий при отправке на доработку
    """
    conn.executescript("""
CREATE TABLE IF NOT EXISTS task_comments (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id    INTEGER NOT NULL,
    user_id    INTEGER NOT NULL,
    event_type TEXT    NOT NULL DEFAULT 'comment',
    body       TEXT,
    file_path  TEXT,
    created_at TEXT    DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_tc_task       ON task_comments(task_id);
CREATE INDEX IF NOT EXISTS idx_tc_user       ON task_comments(user_id);
CREATE INDEX IF NOT EXISTS idx_tc_event_type ON task_comments(event_type);
""")


def _migrate_suggestions_table(conn):
    """Создаёт таблицу suggestions — предложения пользователей по улучшению.

    status:
        'new'         — новое предложение (по умолчанию)
        'in_roadmap'  — принято в дорожную карту администратором
        'rejected'    — отклонено администратором
    """
    conn.executescript("""
CREATE TABLE IF NOT EXISTS suggestions (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL,
    comment     TEXT    NOT NULL,
    file_path   TEXT,
    status      TEXT    NOT NULL DEFAULT 'new',
    created_at  TEXT    DEFAULT CURRENT_TIMESTAMP,
    reviewed_by INTEGER,
    reviewed_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_sg_user   ON suggestions(user_id);
CREATE INDEX IF NOT EXISTS idx_sg_status ON suggestions(status);
""")
