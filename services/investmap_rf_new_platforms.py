# -*- coding: utf-8 -*-
"""Новые свободные площадки региона, которых нет в реестре отслеживания.

Сканер региона (investmap_rf_region_scan) находит объекты, которых нет в
реестре, и относит обычные свободные площадки к «кандидатам». Здесь для них
сохраняются карточки, список отображается на дашборде отдельной плашкой, а
кнопка «Добавить в отслеживаемые» переносит площадку в реестр так же, как
ручное добавление по Global ID. Список перечитывается при каждом скане:
добавленные в реестр и пропавшие из поиска площадки из него удаляются.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from datetime import datetime, timezone
from typing import Any, Callable

from services import investmap_rf_region_scan as scan

logger = logging.getLogger(__name__)

LABEL = "Новые площадки"
_PERSONAL_MARK = "физического лица"
_INDIVIDUAL_INN_LENGTH = 12
_MANUAL_ADD_ACTION = "investmap_rf_registry_manual_add"


def _utc_text(value: datetime | None = None) -> str:
    return (value or datetime.now(timezone.utc)).astimezone(
        timezone.utc
    ).isoformat(timespec="seconds")


def ensure_table(conn) -> None:
    """Создаёт таблицу новых площадок. commit выполняет вызывающий."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS investmap_rf_new_platforms (
            global_id INTEGER PRIMARY KEY,
            name TEXT,
            payload_json TEXT NOT NULL,
            first_seen_at_utc TEXT NOT NULL,
            last_seen_at_utc TEXT NOT NULL
        )
        """
    )


def _platform_name(global_id: int, payload: dict[str, Any]) -> str:
    value = payload.get("siteName") or payload.get("adressObject")
    text = str(value).strip() if value else ""
    return text[:300] if text else f"Площадка {global_id}"


def store_new_platforms(
    conn,
    payloads: dict[int, dict[str, Any]],
    *,
    prune: bool,
    now_text: str,
) -> None:
    """Записывает найденные площадки; при prune удаляет отсутствующие."""
    ensure_table(conn)

    for global_id, payload in payloads.items():
        conn.execute(
            """
            INSERT INTO investmap_rf_new_platforms (
                global_id, name, payload_json,
                first_seen_at_utc, last_seen_at_utc
            ) VALUES (?, ?, ?, ?, ?)
            ON CONFLICT (global_id) DO UPDATE SET
                name = excluded.name,
                payload_json = excluded.payload_json,
                last_seen_at_utc = excluded.last_seen_at_utc
            """,
            (
                int(global_id),
                _platform_name(int(global_id), payload),
                json.dumps(payload, ensure_ascii=False),
                now_text,
                now_text,
            ),
        )

    if prune:
        existing = [
            int(row[0])
            for row in conn.execute(
                "SELECT global_id FROM investmap_rf_new_platforms"
            ).fetchall()
        ]
        for global_id in existing:
            if global_id not in payloads:
                conn.execute(
                    "DELETE FROM investmap_rf_new_platforms WHERE global_id = ?",
                    (global_id,),
                )


def _is_individual_owner(payload: dict[str, Any]) -> bool:
    ownership = json.dumps(
        payload.get("objectOwnershipFormat"), ensure_ascii=False
    )
    if _PERSONAL_MARK in ownership:
        return True

    inn = str(payload.get("inn") or "").strip()
    return inn.isdigit() and len(inn) == _INDIVIDUAL_INN_LENGTH


def mask_individual_owner(payload: dict[str, Any]) -> dict[str, Any]:
    """Скрывает имя и ИНН собственника-физлица."""
    if not _is_individual_owner(payload):
        return payload

    masked = dict(payload)
    if "nameOwner" in masked:
        masked["nameOwner"] = "Физическое лицо"
    masked.pop("inn", None)
    return masked


def get_new_platforms(conn) -> dict[str, Any]:
    """Возвращает список новых площадок в формате групп дашборда."""
    ensure_table(conn)

    rows = conn.execute(
        """
        SELECT global_id, name, payload_json,
               first_seen_at_utc, last_seen_at_utc
        FROM investmap_rf_new_platforms
        ORDER BY global_id
        """
    ).fetchall()

    items = []
    for row in rows:
        try:
            payload = json.loads(row[2])
        except ValueError:
            payload = {}

        items.append(
            {
                "global_id": int(row[0]),
                "name": row[1],
                "payload": mask_individual_owner(payload),
                "first_seen_at_utc": row[3],
                "last_seen_at_utc": row[4],
            }
        )

    return {"label": LABEL, "count": len(items), "items": items}


def refresh_new_platforms(
    get_connection: Callable[[], Any],
    scan_result: dict[str, Any],
    *,
    fetch_platform: Callable[[int], Any] | None = None,
    sleep: Callable[[float], None] = time.sleep,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Сохраняет карточки кандидатов из результата сканирования региона."""
    if scan_result.get("status") != "completed":
        return {"status": "skipped"}

    fetch = fetch_platform or scan.fetch_card
    payloads: dict[int, dict[str, Any]] = {}
    errors = 0

    for global_id in scan_result.get("regular_candidates") or []:
        try:
            card = fetch(int(global_id))
            payloads[int(global_id)] = scan._slim_payload(card.payload)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Новая площадка %s не прочитана: %s", global_id, exc)
            errors += 1
        sleep(scan.CARD_PAUSE_SECONDS)

    prune = bool(scan_result.get("pruned")) and errors == 0

    conn = get_connection()
    try:
        store_new_platforms(
            conn, payloads, prune=prune, now_text=_utc_text(now)
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    return {
        "status": "completed",
        "count": len(payloads),
        "errors": errors,
        "pruned": prune,
    }


def refresh_all_external(
    get_connection: Callable[[], Any], **kwargs: Any
) -> dict[str, Any]:
    """Скан региона: лоты ДОМ.РФ, частные площадки и новые площадки."""
    result = scan.refresh_external_objects(get_connection, **kwargs)

    try:
        refresh_new_platforms(get_connection, result)
    except Exception:  # noqa: BLE001
        logger.exception("Не удалось обновить список новых площадок.")

    return result


def start_background_refresh_all(
    get_connection: Callable[[], Any], **kwargs: Any
) -> bool:
    """Запускает полное сканирование в потоке; False, если оно уже идёт.

    Используется та же блокировка, что и в сканере региона, поэтому
    is_refresh_running() и maybe_refresh_external_objects() работают как раньше.
    """
    lock = scan._refresh_lock
    if not lock.acquire(blocking=False):
        return False

    def _run() -> None:
        try:
            refresh_all_external(get_connection, **kwargs)
        except Exception:  # noqa: BLE001
            logger.exception("Фоновое сканирование региона завершилось ошибкой.")
        finally:
            lock.release()

    try:
        threading.Thread(
            target=_run, name="investmap-external-refresh", daemon=True
        ).start()
    except Exception:
        lock.release()
        raise

    return True


def add_new_platform_to_registry(
    conn,
    global_id: int,
    user_id: int | None,
    *,
    activate: Callable[..., dict[str, Any]] | None = None,
    refresh: Callable[..., dict[str, Any]] | None = None,
    record_success: Callable[..., Any] | None = None,
    write_log: Callable[..., bool] | None = None,
) -> dict[str, Any]:
    """Добавляет площадку из списка новых в отслеживаемые.

    Повторяет ручное добавление: активация, первый API-снимок, отметка
    успешной проверки и запись в журнал в одной транзакции. commit и
    rollback выполняет вызывающая сторона.
    """
    if activate is None:
        from services.investmap_rf_registry import activate_manual_monitored_card

        activate = activate_manual_monitored_card

    if refresh is None:
        from services.investmap_rf_registry_runner import run_registry_card_refresh

        refresh = run_registry_card_refresh

    if record_success is None:
        from services.investmap_rf_registry import record_card_api_check_success

        record_success = record_card_api_check_success

    if write_log is None:
        from core.activity_log import log_action

        write_log = log_action

    if isinstance(global_id, bool) or int(global_id) <= 0:
        raise ValueError("Global ID должен быть положительным целым числом.")
    global_id = int(global_id)

    ensure_table(conn)
    listed = conn.execute(
        "SELECT 1 FROM investmap_rf_new_platforms WHERE global_id = ?",
        (global_id,),
    ).fetchone()
    if listed is None:
        raise ValueError(
            f"Площадки {global_id} нет в списке новых. Обновите список."
        )

    activation = activate(conn, global_id=global_id)

    if activation["action"] == "already_active":
        conn.execute(
            "DELETE FROM investmap_rf_new_platforms WHERE global_id = ?",
            (global_id,),
        )
        return {
            "global_id": global_id,
            "action": "already_active",
            "status": None,
            "message": f"Карточка {global_id} уже добавлена в отслеживаемые.",
        }

    refresh_result = refresh(conn, global_id=global_id)
    item = refresh_result["item"]

    if item is None:
        raise RuntimeError("Проверка API не вернула результат по карточке.")

    if item.status not in {"new", "unchanged"}:
        error = item.error or "Неизвестная ошибка API."

        if "Внешний API не нашёл карточку." in error:
            raise ValueError(
                f"Карточка с Global ID {global_id} не найдена на Инвесткарте РФ."
            )

        raise RuntimeError(
            f"Не удалось проверить карточку {global_id} через API: {error}"
        )

    record_success(conn, global_id=global_id)

    if not write_log(
        conn,
        user_id,
        _MANUAL_ADD_ACTION,
        detail=(
            f"global_id={global_id}; action={activation['action']}; "
            f"snapshot_id={item.snapshot_id}; source=dashboard_new_platforms"
        ),
    ):
        raise RuntimeError("Не удалось записать действие добавления.")

    conn.execute(
        "DELETE FROM investmap_rf_new_platforms WHERE global_id = ?",
        (global_id,),
    )

    snapshot_label = (
        "создан первый снимок" if item.status == "new" else "снимок уже был актуален"
    )
    return {
        "global_id": global_id,
        "action": activation["action"],
        "status": item.status,
        "message": f"Карточка {global_id} добавлена в отслеживаемые: {snapshot_label}.",
    }
