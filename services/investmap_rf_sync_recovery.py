# -*- coding: utf-8 -*-
"""Восстановление синхронизации после перезапуска приложения.

Перезапуск прерывает выполняемый пакет: recover_interrupted_sync_batches
помечает его как failed и ставит план на паузу, после чего ежедневный запуск
пропускается как skipped_overlap до ручного возобновления. Здесь план
возобновляется автоматически, но только если он выполнялся (status = running)
на момент перезапуска. Планы, поставленные на паузу или остановку оператором,
не затрагиваются.
"""

from __future__ import annotations

from typing import Any, Callable

from services.investmap_rf_sync_plans import (
    recover_interrupted_sync_batches,
    resume_sync_plan,
)


def get_running_plan_ids_with_running_batches(conn) -> list[int]:
    """Планы в статусе running, у которых есть пакет в статусе running."""
    rows = conn.execute(
        """
        SELECT DISTINCT b.plan_id
        FROM investmap_rf_sync_batches AS b
        JOIN investmap_rf_sync_plans AS p ON p.id = b.plan_id
        WHERE b.status = 'running'
          AND p.status = 'running'
          AND p.stop_requested = 0
        ORDER BY b.plan_id
        """
    ).fetchall()

    return [int(row[0]) for row in rows]


def recover_and_resume_interrupted(
    conn,
    *,
    recover: Callable[..., list[dict[str, Any]]] = recover_interrupted_sync_batches,
    resume: Callable[..., Any] = resume_sync_plan,
) -> dict[str, Any]:
    """Восстанавливает прерванные пакеты и возобновляет выполнявшиеся планы.

    commit выполняет вызывающая сторона.
    """
    was_running = set(get_running_plan_ids_with_running_batches(conn))
    recovered = recover(conn)

    recovered_ids: list[int] = []
    resumed_ids: list[int] = []
    errors: list[dict[str, Any]] = []

    for item in recovered:
        plan_id = int(item["plan_id"])
        recovered_ids.append(plan_id)

        if plan_id not in was_running:
            continue

        try:
            resume(conn, plan_id=plan_id)
        except ValueError as exc:
            errors.append({"plan_id": plan_id, "error": str(exc)})
        else:
            resumed_ids.append(plan_id)

    return {
        "recovered": recovered_ids,
        "resumed": resumed_ids,
        "errors": errors,
    }
