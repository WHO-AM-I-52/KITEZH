# -*- coding: utf-8 -*-
"""Снятие карточки с мониторинга по подтверждённому HTTP 404 с указанием причины.

Используется кнопкой «Снять» в панели «Площадки, которые не обновились».
Перед снятием карточка перепроверяется в API: если Инвесткарта РФ её нашла,
снимать нельзя. commit и rollback выполняет вызывающая сторона.
"""

from __future__ import annotations

from typing import Any, Callable

from services.investmap_rf_client import InvestmapRfNotFoundError

_REMOVAL_EVENT_TYPE = "deactivated_api_not_found"
_LOG_ACTION = "investmap_rf_registry_deactivate_api_not_found"


def remove_card_not_found_in_api(
    conn,
    global_id: int,
    user_id: int | None,
    reason_code: Any,
    reason_text: Any = None,
    *,
    fetch: Callable[[int], Any] | None = None,
    parse_reason: Callable[..., Any] | None = None,
    deactivate: Callable[..., dict[str, Any]] | None = None,
    apply_reason: Callable[..., Any] | None = None,
    write_log: Callable[..., bool] | None = None,
) -> dict[str, Any]:
    """Снимает карточку с мониторинга, если API подтверждает её отсутствие."""
    if isinstance(global_id, bool) or int(global_id) <= 0:
        raise ValueError("Global ID должен быть положительным целым числом.")
    global_id = int(global_id)

    if fetch is None:
        from services.investmap_rf_client import fetch_card

        fetch = fetch_card

    if parse_reason is None:
        from services.investmap_rf_removal_reasons import parse_removal_reason

        parse_reason = parse_removal_reason

    if deactivate is None:
        from services.investmap_rf_registry import deactivate_card_not_found_in_api

        deactivate = deactivate_card_not_found_in_api

    if apply_reason is None:
        from services.investmap_rf_removal_reasons import apply_removal_reason

        apply_reason = apply_removal_reason

    if write_log is None:
        from core.activity_log import log_action

        write_log = log_action

    # Причина проверяется до обращения к API.
    reason = parse_reason(reason_code, reason_text)

    try:
        fetch(global_id)
    except InvestmapRfNotFoundError:
        pass
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(
            f"Не удалось проверить площадку {global_id} через API: {exc}"
        ) from exc
    else:
        raise ValueError(
            f"Площадка {global_id} найдена на Инвесткарте РФ: "
            "снять по HTTP 404 нельзя."
        )

    result = deactivate(
        conn,
        global_id=global_id,
        changed_by_user_id=user_id,
    )
    apply_reason(
        conn,
        global_id=result["global_id"],
        event_type=_REMOVAL_EVENT_TYPE,
        reason=reason,
    )

    if not write_log(
        conn,
        user_id,
        _LOG_ACTION,
        detail=(
            f"global_id={global_id}; reason={reason.description}; "
            "source=dashboard_api_status"
        ),
    ):
        raise RuntimeError("Не удалось записать действие снятия с мониторинга.")

    return {
        "global_id": global_id,
        "reason": reason.description,
        "message": (
            f"Площадка {global_id} снята с мониторинга: API подтвердил "
            f"отсутствие карточки (HTTP 404). Причина: {reason.description}."
        ),
    }
