# -*- coding: utf-8 -*-
"""Причины снятия площадок с мониторинга Инвесткарты РФ и статистика по ним."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

REASON_SALE = "sale"
REASON_RENT = "rent"
REASON_OTHER = "other"

REASON_LABELS = {
    REASON_SALE: "Продажа",
    REASON_RENT: "Аренда",
    REASON_OTHER: "Другое",
}

OTHER_TEXT_MAX_LENGTH = 300

REMOVAL_EVENT_TYPES = (
    "deactivated_api_not_found",
    "deactivated_operator_not_found",
)

_EVENTS_TABLE = "investmap_rf_monitor_registry_events"


class RemovalReasonError(ValueError):
    """Причина снятия не указана или указана некорректно."""


@dataclass(frozen=True)
class RemovalReason:
    code: str
    text: str | None

    @property
    def label(self) -> str:
        return REASON_LABELS[self.code]

    @property
    def description(self) -> str:
        if self.code == REASON_OTHER:
            return f"{self.label}: {self.text}"
        return self.label


def parse_removal_reason(code: Any, text: Any = None) -> RemovalReason:
    """Проверяет причину снятия, полученную из формы."""
    normalized_code = str(code or "").strip().lower()

    if normalized_code not in REASON_LABELS:
        raise RemovalReasonError(
            "Укажите причину снятия: Продажа, Аренда или Другое."
        )

    if normalized_code != REASON_OTHER:
        return RemovalReason(code=normalized_code, text=None)

    normalized_text = " ".join(str(text or "").split())

    if not normalized_text:
        raise RemovalReasonError(
            "Для причины «Другое» заполните поле с описанием."
        )

    if len(normalized_text) > OTHER_TEXT_MAX_LENGTH:
        raise RemovalReasonError(
            "Описание причины слишком длинное: не более "
            f"{OTHER_TEXT_MAX_LENGTH} символов."
        )

    return RemovalReason(code=normalized_code, text=normalized_text)


def _event_columns(conn) -> set[str]:
    return {
        row[1]
        for row in conn.execute(f"PRAGMA table_info({_EVENTS_TABLE})").fetchall()
    }


def ensure_removal_reason_columns(conn) -> None:
    """Добавляет колонки причины в журнал событий, если их ещё нет."""
    columns = _event_columns(conn)

    if "removal_reason_code" not in columns:
        conn.execute(
            f"ALTER TABLE {_EVENTS_TABLE} ADD COLUMN removal_reason_code TEXT"
        )

    if "removal_reason_text" not in columns:
        conn.execute(
            f"ALTER TABLE {_EVENTS_TABLE} ADD COLUMN removal_reason_text TEXT"
        )


def apply_removal_reason(
    conn,
    *,
    global_id: int,
    event_type: str,
    reason: RemovalReason,
) -> int:
    """
    Записывает причину в последнее событие снятия карточки.

    Вызывается сразу после deactivate_*, в той же транзакции. Не делает
    commit и не закрывает соединение.
    """
    if event_type not in REMOVAL_EVENT_TYPES:
        raise ValueError("Недопустимый тип события снятия.")

    ensure_removal_reason_columns(conn)

    row = conn.execute(
        f"""
        SELECT id
        FROM {_EVENTS_TABLE}
        WHERE global_id = ? AND event_type = ?
        ORDER BY id DESC
        LIMIT 1
        """,
        (global_id, event_type),
    ).fetchone()

    if row is None:
        raise RuntimeError("Не найдено событие снятия для записи причины.")

    event_id = row[0]
    conn.execute(
        f"""
        UPDATE {_EVENTS_TABLE}
        SET
            removal_reason_code = ?,
            removal_reason_text = ?,
            reason = TRIM(COALESCE(reason, '') || ?)
        WHERE id = ?
        """,
        (
            reason.code,
            reason.text,
            f" Причина: {reason.description}.",
            event_id,
        ),
    )
    return int(event_id)


def get_removal_reason_stats(conn) -> dict[str, int]:
    """Возвращает число событий снятия по причинам."""
    stats = {
        REASON_SALE: 0,
        REASON_RENT: 0,
        REASON_OTHER: 0,
        "unspecified": 0,
        "total": 0,
    }
    placeholders = ", ".join("?" for _ in REMOVAL_EVENT_TYPES)

    if "removal_reason_code" not in _event_columns(conn):
        total = conn.execute(
            f"SELECT COUNT(*) FROM {_EVENTS_TABLE} "
            f"WHERE event_type IN ({placeholders})",
            REMOVAL_EVENT_TYPES,
        ).fetchone()[0]
        stats["unspecified"] = int(total)
        stats["total"] = int(total)
        return stats

    rows = conn.execute(
        f"""
        SELECT removal_reason_code, COUNT(*)
        FROM {_EVENTS_TABLE}
        WHERE event_type IN ({placeholders})
        GROUP BY removal_reason_code
        """,
        REMOVAL_EVENT_TYPES,
    ).fetchall()

    for code, count in rows:
        key = code if code in REASON_LABELS else "unspecified"
        stats[key] += int(count)
        stats["total"] += int(count)

    return stats
