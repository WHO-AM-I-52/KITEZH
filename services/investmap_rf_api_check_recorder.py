# -*- coding: utf-8 -*-
"""Запись результатов API-проверок пакета синхронизации в карточки реестра.

Ежедневная синхронизация сохраняет снимки, но поля last_api_check_* карточек
реестра обновлялись только ручной проверкой и неиспользуемым запуском
run_active_registry_batch. Из-за этого панель «Не обновились» показывала
устаревшие проверки. Функция вызывается внутри той же транзакции, что и
сохранение итогов пакета; commit выполняет вызывающая сторона.
"""

from __future__ import annotations

import logging
from typing import Any

from services.investmap_rf_registry import (
    record_card_api_check_error,
    record_card_api_check_success,
    record_card_api_not_found,
)
from services.investmap_rf_registry_runner import _is_api_not_found_error

logger = logging.getLogger(__name__)

_SUCCESS_STATUSES = {"new", "unchanged"}
_ERROR_STATUS = "error"


def _is_not_found_pending(conn, global_id: int) -> bool:
    row = conn.execute(
        """
        SELECT api_not_found_pending_decision
        FROM investmap_rf_monitored_cards
        WHERE global_id = ?
        """,
        (global_id,),
    ).fetchone()

    return row is not None and int(row[0] or 0) == 1


def _record_item(conn, item: Any) -> str:
    status = getattr(item, "status", None)
    error = getattr(item, "error", None)
    global_id = int(item.global_id)

    if status in _SUCCESS_STATUSES:
        record_card_api_check_success(conn, global_id=global_id)
        return "success"

    if status != _ERROR_STATUS:
        return "skipped"

    if _is_api_not_found_error(error):
        # Карточка уже ждёт решения оператора: не дублируем событие каждый день.
        if _is_not_found_pending(conn, global_id):
            return "skipped"

        record_card_api_not_found(
            conn,
            global_id=global_id,
            changed_by_user_id=None,
        )
        return "not_found"

    record_card_api_check_error(
        conn,
        global_id=global_id,
        error=error or "Неизвестная ошибка API-проверки.",
    )
    return "error"


def record_report_api_checks(conn, report) -> dict[str, int]:
    """Обновляет last_api_check_* по каждой карточке из BatchReport.

    Ошибка записи одной карточки (например, она уже снята с мониторинга)
    не прерывает сохранение пакета.
    """
    counts = {
        "success": 0,
        "error": 0,
        "not_found": 0,
        "skipped": 0,
        "failed": 0,
    }

    for item in getattr(report, "items", None) or []:
        try:
            outcome = _record_item(conn, item)
        except ValueError:
            # Карточки нет в реестре или она неактивна.
            outcome = "skipped"
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "Не удалось записать результат API-проверки %s: %s",
                getattr(item, "global_id", None),
                exc,
            )
            outcome = "failed"

        counts[outcome] += 1

    return counts
