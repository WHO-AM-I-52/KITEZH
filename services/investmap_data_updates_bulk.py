"""
Массовые операции над строками квартального плана актуализации.

Общий запрос: один исходящий номер на все строки категории
(например, «Инвест-площадки» — один запрос всем районам).

Модуль работает только с БД и не зависит от Flask и файлового
хранилища: физическое копирование файлов выполняет маршрут.
"""

from __future__ import annotations

import sqlite3


MAX_LETTER_NUMBER_LENGTH = 255


def list_category_record_ids(
    conn: sqlite3.Connection,
    plan_run_id: int,
    category_id: int,
) -> list[int]:
    """Возвращает ID всех строк категории в плане."""
    rows = conn.execute(
        """
        SELECT id
        FROM investmap_update_records
        WHERE plan_run_id = ?
          AND category_id = ?
        ORDER BY id
        """,
        (plan_run_id, category_id),
    ).fetchall()
    return [int(row["id"]) for row in rows]


def apply_category_request(
    conn: sqlite3.Connection,
    plan_run_id: int,
    category_id: int,
    request_letter_number: str,
    updated_by_user_id: int | None,
) -> dict:
    """
    Проставляет один исходящий номер во все строки категории плана.

    Статус planned меняется на request_sent; строки с любым другим
    статусом (в том числе с полученным ответом) статус не меняют.

    Возвращает словарь:
    - record_ids — ID всех строк категории (для привязки документов);
    - status_changed_count — сколько строк перешло planned -> request_sent.

    Коммит транзакции выполняет вызывающая сторона.
    """
    letter_number = (request_letter_number or "").strip()
    if not letter_number:
        raise ValueError("Укажите исходящий номер запроса.")

    if len(letter_number) > MAX_LETTER_NUMBER_LENGTH:
        raise ValueError(
            "Исходящий номер запроса слишком длинный "
            f"(максимум {MAX_LETTER_NUMBER_LENGTH} символов)."
        )

    if updated_by_user_id is not None:
        user = conn.execute(
            "SELECT id FROM users WHERE id = ?",
            (updated_by_user_id,),
        ).fetchone()
        if user is None:
            raise ValueError("Пользователь-автор не найден.")

    record_ids = list_category_record_ids(conn, plan_run_id, category_id)
    if not record_ids:
        raise ValueError("В плане нет строк этой категории.")

    status_changed_count = conn.execute(
        """
        SELECT COUNT(*)
        FROM investmap_update_records
        WHERE plan_run_id = ?
          AND category_id = ?
          AND status = 'planned'
        """,
        (plan_run_id, category_id),
    ).fetchone()[0]

    cursor = conn.execute(
        """
        UPDATE investmap_update_records
        SET
            request_letter_number = ?,
            status = CASE
                WHEN status = 'planned' THEN 'request_sent'
                ELSE status
            END,
            updated_by_user_id = ?,
            updated_at = CURRENT_TIMESTAMP
        WHERE plan_run_id = ?
          AND category_id = ?
        """,
        (
            letter_number,
            updated_by_user_id,
            plan_run_id,
            category_id,
        ),
    )

    if cursor.rowcount != len(record_ids):
        raise RuntimeError(
            "Не удалось обновить все строки категории "
            f"({cursor.rowcount} из {len(record_ids)})."
        )

    return {
        "record_ids": record_ids,
        "status_changed_count": int(status_changed_count),
    }
