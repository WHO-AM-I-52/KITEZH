# -*- coding: utf-8 -*-
"""Карточки реестра Инвесткарты РФ, которые не обновились по результату API-проверки."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

STALE_DAYS = 3
MAX_ITEMS = 2000

CATEGORY_ERROR = "error"
CATEGORY_NO_RESULT = "no_result"
CATEGORY_STALE = "stale"

CATEGORY_LABELS = {
    CATEGORY_ERROR: "Ошибка проверки",
    CATEGORY_NO_RESULT: "Нет результата",
    CATEGORY_STALE: "Проверка устарела",
}

_CATEGORY_ORDER = {
    CATEGORY_ERROR: 0,
    CATEGORY_NO_RESULT: 1,
    CATEGORY_STALE: 2,
}

_STATUS_SUCCESS = "success"
_STATUS_ERROR = "error"
_STATUS_NOT_FOUND_PENDING = "not_found_pending"


def _parse_utc(value: Any) -> datetime | None:
    if value is None:
        return None

    try:
        parsed = datetime.fromisoformat(str(value).strip())
    except ValueError:
        return None

    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)

    return parsed.astimezone(timezone.utc)


def _classify(
    status: str,
    checked_at: datetime | None,
    threshold: datetime,
) -> str | None:
    if status == _STATUS_NOT_FOUND_PENDING:
        return None

    if not status:
        return CATEGORY_NO_RESULT

    if status == _STATUS_ERROR:
        return CATEGORY_ERROR

    if status == _STATUS_SUCCESS:
        if checked_at is None or checked_at < threshold:
            return CATEGORY_STALE

    return None


def get_api_status_overview(
    conn,
    *,
    manager_name: str | None = None,
    now: datetime | None = None,
    stale_days: int = STALE_DAYS,
    limit: int = MAX_ITEMS,
) -> dict[str, Any]:
    """
    Возвращает активные карточки, по которым нет свежей успешной проверки API.

    Категории: последняя проверка завершилась ошибкой, результата проверки
    нет, либо последняя успешная проверка старше stale_days суток.
    Карточки, ожидающие решения по 404, учитываются отдельной панелью
    дашборда и здесь не показываются.
    """
    if isinstance(stale_days, bool) or not isinstance(stale_days, int) or stale_days < 1:
        raise ValueError("stale_days должен быть положительным целым числом.")

    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise ValueError("limit должен быть положительным целым числом.")

    current_time = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    threshold = current_time - timedelta(days=stale_days)

    normalized_manager = (manager_name or "").strip()
    params: list[Any] = []
    manager_sql = ""

    if normalized_manager:
        manager_sql = "AND a.manager_name = ?"
        params.append(normalized_manager)

    rows = conn.execute(
        f"""
        SELECT
            m.global_id,
            m.last_api_check_at_utc,
            m.last_api_check_status,
            m.last_api_check_error,
            a.manager_name
        FROM investmap_rf_monitored_cards AS m
        LEFT JOIN investmap_rf_card_manager_assignments AS a
            ON a.global_id = m.global_id
        WHERE m.is_active = 1
        {manager_sql}
        """,
        params,
    ).fetchall()

    counts = {
        CATEGORY_ERROR: 0,
        CATEGORY_NO_RESULT: 0,
        CATEGORY_STALE: 0,
        "total": 0,
    }
    items: list[dict[str, Any]] = []

    for row in rows:
        status = str(row[2] or "").strip()
        checked_at = _parse_utc(row[1])
        category = _classify(status, checked_at, threshold)

        if category is None:
            continue

        counts[category] += 1
        counts["total"] += 1
        items.append(
            {
                "global_id": row[0],
                "category": category,
                "category_label": CATEGORY_LABELS[category],
                "status": status or None,
                "error": row[3] or None,
                "last_check_at_utc": row[1] or None,
                "manager_name": row[4] or None,
            }
        )

    items.sort(
        key=lambda item: (
            _CATEGORY_ORDER[item["category"]],
            item["global_id"],
        )
    )

    return {
        "stale_days": stale_days,
        "counts": counts,
        "items": items[:limit],
        "is_truncated": len(items) > limit,
    }
