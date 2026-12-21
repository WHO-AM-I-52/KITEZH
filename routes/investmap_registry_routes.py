# -*- coding: utf-8 -*-
# routes/investmap_registry_routes.py — реестр отслеживаемых карточек
# Инвесткарты РФ: импорт XLSX, ручное добавление, точечное обновление,
# решения оператора и снятие с мониторинга.
# Перенесено из routes/investmap_routes.py без изменения логики (этап A4).

from flask import (
    current_app,
    flash,
    redirect,
    request,
    session,
    url_for,
)

from core.activity_log import log_action
from core.auth_utils import (
    admin_required,
    login_required,
    permission_required,
)
from db import get_db
from routes.investmap_bp import investmap_bp
from routes.investmap_monitor_routes import _registry_monitor_url
from services.investmap_rf_registry import (
    deactivate_card_not_found_by_operator,
    deactivate_card_not_found_in_api,
    import_monitored_cards_xlsx,
    keep_card_not_found_by_operator,
    record_card_api_check_error,
    record_card_api_check_success,
    record_card_api_not_found,
    activate_manual_monitored_card,
)
from services.investmap_rf_registry_runner import run_registry_card_refresh
from services.investmap_rf_removal_reasons import (
    apply_removal_reason,
    parse_removal_reason,
)


def _current_user_id():
    """ID текущего пользователя из сессии (g.user в проекте не задаётся)."""
    return session.get("user_id")


@investmap_bp.route("/investmap-rf/monitor/import", methods=["POST"])
@login_required
@permission_required("can_view_investmap")
def import_investmap_rf_monitor_registry():
    uploaded_file = request.files.get("xlsx_file")

    if uploaded_file is None or not uploaded_file.filename:
        flash("Выберите XLSX-файл для импорта.", "danger")
        return redirect(url_for("investmap.investmap_rf_monitor"))

    source_filename = uploaded_file.filename.strip()

    if not source_filename.lower().endswith(".xlsx"):
        flash("Поддерживаются только файлы формата .xlsx.", "danger")
        return redirect(url_for("investmap.investmap_rf_monitor"))

    xlsx_bytes = uploaded_file.read()

    if not xlsx_bytes:
        flash("Выбранный XLSX-файл пустой.", "danger")
        return redirect(url_for("investmap.investmap_rf_monitor"))

    conn = get_db()

    try:
        report = import_monitored_cards_xlsx(
            conn=conn,
            xlsx_bytes=xlsx_bytes,
            source_filename=source_filename,
        )
        conn.commit()
    except (RuntimeError, ValueError) as exc:
        conn.rollback()
        flash(f"Импорт не выполнен: {exc}", "danger")
        return redirect(url_for("investmap.investmap_rf_monitor"))
    except Exception:
        conn.rollback()
        current_app.logger.exception(
            "Ошибка импорта реестра мониторинга Инвесткарты РФ."
        )
        flash("Импорт не выполнен из-за внутренней ошибки.", "danger")
        return redirect(url_for("investmap.investmap_rf_monitor"))
    finally:
        conn.close()

    flash(
        "Импорт завершён: "
        f"свободных строк — {report['free_rows']}, "
        f"добавлено — {report['added']}, "
        f"реактивировано — {report['reactivated']}, "
        f"снято с мониторинга — {report['deactivated']}, "
        f"некорректных строк — {report['invalid_rows']}.",
        "success",
    )

    return redirect(url_for("investmap.investmap_rf_monitor"))


@investmap_bp.route(
    "/investmap-rf/monitor/registry/<int:global_id>/deactivate-api-not-found",
    methods=["POST"],
)
@login_required
@admin_required
def deactivate_investmap_rf_monitor_registry_card(global_id):
    """Снимает карточку с мониторинга после подтверждённого HTTP 404."""
    user_id = _current_user_id()
    conn = get_db()

    try:
        reason = parse_removal_reason(
            request.form.get("removal_reason_code"),
            request.form.get("removal_reason_text"),
        )

        result = deactivate_card_not_found_in_api(
            conn,
            global_id=global_id,
            changed_by_user_id=user_id,
        )
        apply_removal_reason(
            conn,
            global_id=result["global_id"],
            event_type="deactivated_api_not_found",
            reason=reason,
        )

        if not log_action(
            conn,
            user_id,
            "investmap_rf_registry_deactivate_api_not_found",
            detail=f"global_id={global_id}; reason={reason.description}",
        ):
            raise RuntimeError(
                "Не удалось записать действие снятия с мониторинга."
            )

        conn.commit()

    except ValueError as exc:
        conn.rollback()
        flash(str(exc), "danger")

    except Exception:
        conn.rollback()
        current_app.logger.exception(
            "Ошибка ручного снятия с мониторинга Инвесткарты РФ: "
            "global_id=%s",
            global_id,
        )
        flash(
            "Не удалось снять площадку с мониторинга из-за внутренней ошибки.",
            "danger",
        )

    else:
        flash(
            f"Площадка {result['global_id']} снята с мониторинга: "
            "внешний API подтвердил отсутствие карточки (HTTP 404). "
            f"Причина: {reason.description}.",
            "success",
        )

    finally:
        conn.close()

    return redirect(_registry_monitor_url(global_id))


@investmap_bp.route(
    "/investmap-rf/monitor/registry/manual-add",
    methods=["POST"],
)
@login_required
@permission_required("can_refresh_investmap_rf_cards")
def add_manual_investmap_rf_monitor_card():
    """
    Проверяет Global ID через API и добавляет карточку в мониторинг.

    Активация записи, первый API-снимок и журналирование выполняются
    одной транзакцией. При ошибке API или отсутствии карточки все
    изменения реестра откатываются.
    """
    raw_global_id = (request.form.get("global_id") or "").strip()

    try:
        global_id = int(raw_global_id)
    except (TypeError, ValueError):
        flash("Введите положительный целый Global ID.", "danger")
        return redirect(url_for("investmap.investmap_rf_monitor"))

    if global_id <= 0:
        flash("Global ID должен быть положительным целым числом.", "danger")
        return redirect(url_for("investmap.investmap_rf_monitor"))

    user_id = _current_user_id()
    conn = get_db()

    try:
        activation = activate_manual_monitored_card(
            conn,
            global_id=global_id,
        )

        if activation["action"] == "already_active":
            conn.rollback()
            flash(
                f"Карточка {global_id} уже добавлена в отслеживаемые.",
                "info",
            )
            return redirect(_registry_monitor_url(global_id))

        refresh_result = run_registry_card_refresh(
            conn,
            global_id=global_id,
        )
        item = refresh_result["item"]

        if item is None:
            raise RuntimeError(
                "Проверка API не вернула результат по карточке."
            )

        if item.status not in {"new", "unchanged"}:
            error = item.error or "Неизвестная ошибка API."

            if "Внешний API не нашёл карточку." in error:
                raise ValueError(
                    f"Карточка с Global ID {global_id} не найдена "
                    "на Инвесткарте РФ."
                )

            raise RuntimeError(
                f"Не удалось проверить карточку {global_id} через API: "
                f"{error}"
            )

        result = record_card_api_check_success(
            conn,
            global_id=global_id,
        )

        if not log_action(
            conn,
            user_id,
            "investmap_rf_registry_manual_add",
            detail=(
                f"global_id={global_id}; "
                f"action={activation['action']}; "
                f"snapshot_id={item.snapshot_id}"
            ),
        ):
            raise RuntimeError(
                "Не удалось записать действие ручного добавления."
            )

        conn.commit()

    except (RuntimeError, ValueError) as error:
        conn.rollback()
        flash(str(error), "danger")
        return redirect(url_for("investmap.investmap_rf_monitor"))
    except Exception:
        conn.rollback()
        current_app.logger.exception(
            "Ошибка ручного добавления карточки в мониторинг "
            "Инвесткарты РФ: global_id=%s",
            raw_global_id,
        )
        flash(
            "Не удалось проверить и добавить карточку в мониторинг.",
            "danger",
        )
        return redirect(url_for("investmap.investmap_rf_monitor"))
    finally:
        conn.close()

    action_labels = {
        "added": "добавлена в отслеживаемые",
        "reactivated": "повторно добавлена в отслеживаемые",
    }
    action_label = action_labels.get(
        activation["action"],
        "добавлена в отслеживаемые",
    )

    snapshot_label = (
        "создан первый снимок"
        if item.status == "new"
        else "снимок уже был актуален"
    )
    flash(
        f"Карточка {result['global_id']} {action_label}: "
        f"{snapshot_label}.",
        "success",
    )
    return redirect(_registry_monitor_url(global_id))


@investmap_bp.route(
    "/investmap-rf/monitor/registry/<int:global_id>/refresh",
    methods=["POST"],
)
@login_required
@permission_required("can_refresh_investmap_rf_cards")
def refresh_investmap_rf_monitor_registry_card(global_id):
    """Точечно обновляет одну активную площадку реестра."""
    user_id = _current_user_id()
    conn = get_db()

    try:
        refresh_result = run_registry_card_refresh(
            conn,
            global_id=global_id,
        )
        item = refresh_result["item"]

        if item is None:
            raise RuntimeError("Точечное обновление не вернуло результат.")

        if item.status in {"new", "unchanged"}:
            result = record_card_api_check_success(
                conn,
                global_id=global_id,
            )
            if not log_action(
                conn,
                user_id,
                "investmap_rf_registry_refresh",
                detail=(
                    f"global_id={global_id}; "
                    f"status={item.status}; "
                    f"snapshot_id={item.snapshot_id}"
                ),
            ):
                raise RuntimeError(
                    "Не удалось записать действие точечного обновления."
                )
            conn.commit()

            message = (
                f"Площадка {result['global_id']} обновлена: "
                f"{'создан новый снимок' if item.status == 'new' else 'изменений нет'}."
            )
            flash(message, "success")
            return redirect(_registry_monitor_url(global_id))

        error = item.error or "Неизвестная ошибка обновления."
        if "Внешний API не нашёл карточку." in error:
            result = record_card_api_not_found(
                conn,
                global_id=global_id,
                changed_by_user_id=user_id,
            )
            if not log_action(
                conn,
                user_id,
                "investmap_rf_registry_api_not_found_detected",
                detail=f"global_id={global_id}",
            ):
                raise RuntimeError(
                    "Не удалось записать результат проверки карточки."
                )
            conn.commit()
            flash(
                f"Площадка {result['global_id']} не найдена на Инвесткарте РФ. "
                "Проверьте статус подписания на ГИС «Экономика» и примите "
                "решение в реестре активных площадок.",
                "warning",
            )
            return redirect(_registry_monitor_url(global_id))

        result = record_card_api_check_error(
            conn,
            global_id=global_id,
            error=error,
        )
        if not log_action(
            conn,
            user_id,
            "investmap_rf_registry_refresh_error",
            detail=f"global_id={global_id}; error={result['error']}",
        ):
            raise RuntimeError(
                "Не удалось записать ошибку точечного обновления."
            )
        conn.commit()
        flash(
            f"Площадка {result['global_id']}: обновление не выполнено. "
            "Ошибка сохранена в реестре.",
            "danger",
        )

    except ValueError as exc:
        conn.rollback()
        flash(str(exc), "danger")

    except Exception:
        conn.rollback()
        current_app.logger.exception(
            "Ошибка точечного обновления Инвесткарты РФ: global_id=%s",
            global_id,
        )
        flash(
            "Не удалось обновить площадку из-за внутренней ошибки.",
            "danger",
        )

    finally:
        conn.close()

    return redirect(_registry_monitor_url(global_id))


@investmap_bp.route(
    "/investmap-rf/monitor/registry/<int:global_id>/keep-not-found",
    methods=["POST"],
)
@login_required
@admin_required
def keep_investmap_rf_monitor_registry_card(global_id):
    """Оставляет площадку в мониторинге после решения оператора."""
    user_id = _current_user_id()
    conn = get_db()

    try:
        result = keep_card_not_found_by_operator(
            conn,
            global_id=global_id,
            changed_by_user_id=user_id,
        )
        if not log_action(
            conn,
            user_id,
            "investmap_rf_registry_keep_not_found",
            detail=f"global_id={global_id}",
        ):
            raise RuntimeError("Не удалось записать решение оператора.")
        conn.commit()

    except ValueError as exc:
        conn.rollback()
        flash(str(exc), "danger")

    except Exception:
        conn.rollback()
        current_app.logger.exception(
            "Ошибка решения оставить площадку в мониторинге: global_id=%s",
            global_id,
        )
        flash("Не удалось сохранить решение оператора.", "danger")

    else:
        flash(
            f"Площадка {result['global_id']} оставлена в отслеживании.",
            "success",
        )

    finally:
        conn.close()

    return redirect(_registry_monitor_url(global_id))


@investmap_bp.route(
    "/investmap-rf/monitor/registry/<int:global_id>/"
    "deactivate-operator-not-found",
    methods=["POST"],
)
@login_required
@admin_required
def deactivate_investmap_rf_monitor_registry_card_by_operator(global_id):
    """Снимает площадку после решения оператора о её отсутствии на карте."""
    user_id = _current_user_id()
    conn = get_db()

    try:
        reason = parse_removal_reason(
            request.form.get("removal_reason_code"),
            request.form.get("removal_reason_text"),
        )

        result = deactivate_card_not_found_by_operator(
            conn,
            global_id=global_id,
            changed_by_user_id=user_id,
        )
        apply_removal_reason(
            conn,
            global_id=result["global_id"],
            event_type="deactivated_operator_not_found",
            reason=reason,
        )

        if not log_action(
            conn,
            user_id,
            "investmap_rf_registry_deactivate_operator_not_found",
            detail=f"global_id={global_id}; reason={reason.description}",
        ):
            raise RuntimeError("Не удалось записать решение оператора.")
        conn.commit()

    except ValueError as exc:
        conn.rollback()
        flash(str(exc), "danger")

    except Exception:
        conn.rollback()
        current_app.logger.exception(
            "Ошибка ручного снятия площадки после проверки карты: "
            "global_id=%s",
            global_id,
        )
        flash("Не удалось снять площадку с мониторинга.", "danger")

    else:
        flash(
            f"Площадка {result['global_id']} снята с отслеживания "
            f"по решению оператора. Причина: {reason.description}.",
            "success",
        )

    finally:
        conn.close()

    return redirect(_registry_monitor_url(global_id))
