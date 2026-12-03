import json
import os
import uuid
import sqlite3
from flask import (
    abort,
    Blueprint,
    current_app,
    render_template,
    request,
    redirect,
    jsonify,
    flash,
    g,
    redirect,
    session,
    url_for,
    send_file,
)
from services.investmap_data_updates_export import (
    build_update_plan_export_xlsx,
)
from core.activity_log import log_action
from core.auth_utils import (
    admin_required,
    get_user_perm,
    login_required,
    permission_required,
)
from werkzeug.utils import secure_filename
from db import get_db, UPLOADS_DIR
from services.investmap_rf_monitor_queries import (
    get_investmap_dashboard_details,
    get_investmap_dashboard_summary,
    get_investmap_fill_history,
    get_monitor_card_detail,
    get_monitor_cards,
    get_monitor_registry_cards,
    get_monitor_registry_events,
    get_monitor_summary,
)
from services.investmap_rf_monitor_export import (
    build_monitor_export_xlsx,
)
from core.kitezh_logger import err_logger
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
from services.investmap_rf_client import (
    InvestmapRfClientError,
    InvestmapRfNotFoundError,
)
from services.investmap_data_updates_service import (
    create_or_get_update_plan,
    get_update_plan_by_id,
    list_update_plans,
    list_update_records,
    update_record_details,
    update_record_status,
    add_record_document,
    list_record_documents,
)

investmap_bp = Blueprint('investmap', __name__)
INVESTMAP_UPDATES_UPLOAD_DIR = os.path.join(
    UPLOADS_DIR,
    "investmap_updates",
)
os.makedirs(INVESTMAP_UPDATES_UPLOAD_DIR, exist_ok=True)


@investmap_bp.route('/investmap')
@login_required
@permission_required('can_view_investmap')
def investmap():
    """Главная страница — плитки навигации."""
    return render_template('investmap.html')

@investmap_bp.route("/investmap/dashboard")
@login_required
@permission_required("can_view_investmap_dashboard")
def investmap_dashboard():
    """Отображает отдельный read-only дашборд Инвесткарты."""
    return render_template("investmap_dashboard.html")


@investmap_bp.route("/investmap/dashboard/data")
@login_required
@permission_required("can_view_investmap_dashboard")
def investmap_dashboard_data():
    """Возвращает агрегированные данные read-only дашборда Инвесткарты."""
    user = getattr(g, "user", {}).get("login", "unknown")
    db = None

    try:
        date_from = request.args.get("date_from")
        date_to = request.args.get("date_to")
        manager_name = request.args.get("manager_name")

        db = get_db()
        result = get_investmap_dashboard_summary(
            db,
            date_from=date_from,
            date_to=date_to,
            manager_name=manager_name,
        )
        result["fill_history"] = get_investmap_fill_history(
            db,
            date_from=date_from,
            date_to=date_to,
            manager_name=manager_name,
        )
        return jsonify(result)

    except ValueError as exc:
        return jsonify({
            "error": str(exc),
        }), 400

    except Exception as exc:
        err_logger.exception(
            "investmap_dashboard_data error | user=%s | %s",
            user,
            exc,
        )
        return jsonify({
            "error": "Внутренняя ошибка сервера.",
        }), 500

    finally:
        if db is not None:
            try:
                db.close()
            except Exception:
                err_logger.exception(
                    "investmap_dashboard_data close error | user=%s",
                    user,
                )

@investmap_bp.route("/investmap/dashboard/details")
@login_required
@permission_required("can_view_investmap_dashboard")
def investmap_dashboard_details():
    """Возвращает постраничную read-only детализацию KPI дашборда."""
    user = getattr(g, "user", {}).get("login", "unknown")
    db = None

    try:
        kind = request.args.get("kind", "").strip()
        date_from = request.args.get("date_from")
        date_to = request.args.get("date_to")
        manager_name = request.args.get("manager_name")

        try:
            limit = int(request.args.get("limit", "50"))
            offset = int(request.args.get("offset", "0"))
        except (TypeError, ValueError):
            return jsonify({
                "error": "limit и offset должны быть целыми числами.",
            }), 400

        db = get_db()
        result = get_investmap_dashboard_details(
            db,
            kind=kind,
            date_from=date_from,
            date_to=date_to,
            manager_name=manager_name,
            limit=limit,
            offset=offset,
        )
        return jsonify(result)

    except ValueError as exc:
        return jsonify({
            "error": str(exc),
        }), 400

    except Exception as exc:
        err_logger.exception(
            "investmap_dashboard_details error | user=%s | %s",
            user,
            exc,
        )
        return jsonify({
            "error": "Внутренняя ошибка сервера.",
        }), 500

    finally:
        if db is not None:
            try:
                db.close()
            except Exception:
                err_logger.exception(
                    "investmap_dashboard_details close error | user=%s",
                    user,
                )

_MONITOR_CARDS_PER_PAGE = 50


def _monitor_query_positive_int(name: str) -> int | None:
    value = request.args.get(name)

    if value is None or not value.strip():
        return None

    try:
        parsed = int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} должен быть положительным целым числом.") from None

    if parsed <= 0:
        raise ValueError(f"{name} должен быть положительным целым числом.")

    return parsed

def _registry_monitor_url(global_id: int | None = None) -> str:
    """Возвращает URL мониторинга с раскрытым реестром."""
    query: dict[str, int] = {"registry": 1}

    if global_id is not None:
        query["registry_global_id"] = global_id

    return url_for("investmap.investmap_rf_monitor", **query)

@investmap_bp.route('/investmap/rf-monitor')
@login_required
@permission_required('can_view_investmap')
def investmap_rf_monitor():
    """Read-only мониторинг сохранённых API-снимков Инвесткарты РФ."""
    user = getattr(g, 'user', {}).get('login', 'unknown')
    db = None

    try:
        page = _monitor_query_positive_int("page") or 1
        search_global_id = _monitor_query_positive_int("global_id")
        registry_search_global_id = _monitor_query_positive_int(
            "registry_global_id"
        )

        db = get_db()
        cards_page = get_monitor_cards(
            db,
            page=page,
            per_page=_MONITOR_CARDS_PER_PAGE,
            global_id=search_global_id,
        )

        return render_template(
            'investmap_rf_monitor.html',
            summary=get_monitor_summary(db),
            cards_page=cards_page,
            registry_cards=get_monitor_registry_cards(
                db,
                global_id=registry_search_global_id,
            ),
            registry_search_global_id=registry_search_global_id,
            registry_events=get_monitor_registry_events(db),
            is_admin=session.get('role') == 'admin',
            can_refresh_investmap_rf_cards=get_user_perm(
                'can_refresh_investmap_rf_cards'
            ),
        )
    except Exception as exc:
        err_logger.exception(
            'investmap_rf_monitor error | user=%s | %s',
            user,
            exc,
        )
        flash('Ошибка при загрузке мониторинга Инвесткарты РФ.', 'error')
        return render_template(
            'investmap_rf_monitor.html',
            summary={
                'cards_count': 0,
                'snapshots_count': 0,
                'changed_cards_count': 0,
            },
            cards_page={
                'items': [],
                'total': 0,
                'page': 1,
                'per_page': _MONITOR_CARDS_PER_PAGE,
                'pages': 1,
                'search_global_id': None,
                'first_item_number': 0,
                'last_item_number': 0,
            },
            registry_cards=[],
            registry_events=[],
            registry_search_global_id=None,
            is_admin=session.get('role') == 'admin',
            can_refresh_investmap_rf_cards=get_user_perm(
                'can_refresh_investmap_rf_cards'
            ),
        ), 500
    finally:
        if db is not None:
            try:
                db.close()
            except Exception:
                err_logger.exception(
                    'investmap_rf_monitor close error | user=%s',
                    user,
                )

@investmap_bp.route("/investmap/rf-monitor/export.xlsx")
@login_required
@permission_required("can_view_investmap")
def export_investmap_rf_monitor():
    """Скачивает read-only XLSX-выгрузку мониторинга Инвесткарты РФ."""
    user = getattr(g, "user", {}).get("login", "unknown")
    db = None

    try:
        db = get_db()
        output = build_monitor_export_xlsx(db)

        return send_file(
            output,
            as_attachment=True,
            download_name="investmap_rf_monitor.xlsx",
            mimetype=(
                "application/vnd.openxmlformats-officedocument."
                "spreadsheetml.sheet"
            ),
        )
    except Exception as exc:
        err_logger.exception(
            "export_investmap_rf_monitor error | user=%s | %s",
            user,
            exc,
        )
        flash(
            "Не удалось сформировать Excel-выгрузку мониторинга "
            "Инвесткарты РФ.",
            "error",
        )
        return redirect(url_for("investmap.investmap_rf_monitor"))
    finally:
        if db is not None:
            try:
                db.close()
            except Exception:
                err_logger.exception(
                    "export_investmap_rf_monitor close error | user=%s",
                    user,
                )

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
    user_id = getattr(g, "user", {}).get("id")
    conn = get_db()

    try:
        result = deactivate_card_not_found_in_api(
            conn,
            global_id=global_id,
            changed_by_user_id=user_id,
        )

        if not log_action(
            conn,
            user_id,
            "investmap_rf_registry_deactivate_api_not_found",
            detail=f"global_id={global_id}",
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
            "внешний API подтвердил отсутствие карточки (HTTP 404).",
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

    user_id = getattr(g, "user", {}).get("id")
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
    user_id = getattr(g, "user", {}).get("id")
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
    user_id = getattr(g, "user", {}).get("id")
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
    user_id = getattr(g, "user", {}).get("id")
    conn = get_db()

    try:
        result = deactivate_card_not_found_by_operator(
            conn,
            global_id=global_id,
            changed_by_user_id=user_id,
        )
        if not log_action(
            conn,
            user_id,
            "investmap_rf_registry_deactivate_operator_not_found",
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
            "Ошибка ручного снятия площадки после проверки карты: "
            "global_id=%s",
            global_id,
        )
        flash("Не удалось снять площадку с мониторинга.", "danger")

    else:
        flash(
            f"Площадка {result['global_id']} снята с отслеживания "
            "по решению оператора.",
            "success",
        )

    finally:
        conn.close()

    return redirect(_registry_monitor_url(global_id))

@investmap_bp.route('/investmap/rf-monitor/<int:global_id>')
@login_required
@permission_required('can_view_investmap')
def investmap_rf_monitor_detail(global_id):
    """Read-only просмотр снимков и изменений одной карточки."""
    user = getattr(g, 'user', {}).get('login', 'unknown')
    db = None

    try:
        db = get_db()

        try:
            from_snapshot_id = _monitor_query_positive_int(
                "from_snapshot_id"
            )
            to_snapshot_id = _monitor_query_positive_int(
                "to_snapshot_id"
            )
        except ValueError as exc:
            flash(str(exc), "warning")
            from_snapshot_id = None
            to_snapshot_id = None

        monitor_card = get_monitor_card_detail(
            db,
            global_id,
            from_snapshot_id=from_snapshot_id,
            to_snapshot_id=to_snapshot_id,
        )

        if monitor_card is None:
            flash(
                f'Снимки для карточки {global_id} пока не найдены.',
                'error',
            )
            return redirect(url_for('investmap.investmap_rf_monitor'))

        return render_template(
            'investmap_rf_monitor_detail.html',
            monitor_card=monitor_card,
        )
    except Exception as exc:
        err_logger.exception(
            'investmap_rf_monitor_detail error | '
            'user=%s | global_id=%s | %s',
            user,
            global_id,
            exc,
        )
        flash(
            'Ошибка при загрузке карточки мониторинга Инвесткарты РФ.',
            'error',
        )
        return redirect(url_for('investmap.investmap_rf_monitor'))
    finally:
        if db is not None:
            try:
                db.close()
            except Exception:
                err_logger.exception(
                    'investmap_rf_monitor_detail close error | '
                    'user=%s | global_id=%s',
                    user,
                    global_id,
                )


@investmap_bp.route('/investmap/v2/rules')
@login_required
@permission_required('can_investmap_rules')
def investmap_v2_rules():
    """Список правил рекомендаций."""
    db = None
    try:
        db = get_db()
        rules = db.execute("""
            SELECT r.id, r.source_field, r.source_value,
                   r.target_field, r.recommended_text,
                   sf.display_name AS source_display,
                   tf.display_name AS target_display
            FROM investmap_rules r
            LEFT JOIN investmap_fields sf ON sf.tech_name = r.source_field
            LEFT JOIN investmap_fields tf ON tf.tech_name = r.target_field
            ORDER BY r.id
        """).fetchall()
        fields = db.execute(
            "SELECT tech_name, display_name FROM investmap_fields ORDER BY display_name"
        ).fetchall()
        return render_template('investmap_v2_rules.html', rules=rules, fields=fields)
    finally:
        if db is not None:
            try:
                db.close()
            except Exception:
                err_logger.exception('investmap_v2_rules close error')


@investmap_bp.route('/investmap/v2/rules/add', methods=['POST'])
@login_required
@permission_required('can_investmap_rules')
def investmap_v2_rules_add():
    """Добавить новое правило рекомендации."""
    source_field = request.form.get('source_field', '').strip()
    source_value = request.form.get('source_value', '').strip()
    target_field = request.form.get('target_field', '').strip()
    recommended_text = request.form.get('recommended_text', '').strip()

    if not all([source_field, source_value, target_field, recommended_text]):
        flash('Все поля обязательны.', 'error')
        return redirect(url_for('investmap.investmap_v2_rules'))

    user = getattr(g, 'user', {}).get('login', 'unknown')
    db = None
    try:
        db = get_db()
        db.execute(
            """INSERT INTO investmap_rules
               (source_field, source_value, target_field, recommended_text)
               VALUES (?, ?, ?, ?)""",
            (source_field, source_value, target_field, recommended_text)
        )
        db.commit()
        log_action(db, getattr(g, 'user', {}).get('id'), 'investmap_rules_add',
                   detail=f'source={source_field}:{source_value} → target={target_field}')
        flash('Правило добавлено.', 'success')
        return redirect(url_for('investmap.investmap_v2_rules'))
    finally:
        if db is not None:
            try:
                db.close()
            except Exception:
                err_logger.exception('investmap_v2_rules_add close error | user=%s', user)


@investmap_bp.route('/investmap/v2/rules/delete/<int:rule_id>', methods=['POST'])
@login_required
@permission_required('can_investmap_rules')
def investmap_v2_rules_delete(rule_id):
    """Удалить правило рекомендации."""
    user = getattr(g, 'user', {}).get('login', 'unknown')
    db = None
    try:
        db = get_db()
        db.execute("DELETE FROM investmap_rules WHERE id = ?", (rule_id,))
        db.commit()
        log_action(db, getattr(g, 'user', {}).get('id'), 'investmap_rules_delete',
                   detail=f'rule_id={rule_id}')
        flash('Правило удалено.', 'success')
        return redirect(url_for('investmap.investmap_v2_rules'))
    finally:
        if db is not None:
            try:
                db.close()
            except Exception:
                err_logger.exception('investmap_v2_rules_delete close error | user=%s', user)


@investmap_bp.route('/investmap/v2/rules/values')
@login_required
@permission_required('can_investmap_rules')
def investmap_v2_rules_values():
    """
    AJAX: вернуть список значений классификатора для выбранного source_field.

    GET /investmap/v2/rules/values?field=<tech_name>
    Возвращает JSON: list[str]
    """
    tech_name = request.args.get('field', '').strip()
    if not tech_name:
        return jsonify([])
    db = None
    try:
        db = get_db()
        row = db.execute(
            "SELECT classifier_num FROM investmap_fields WHERE tech_name = ?",
            (tech_name,)
        ).fetchone()
        if not row or not row['classifier_num']:
            return jsonify([])
        values = db.execute(
            "SELECT value FROM investmap_classifiers WHERE classifier_num = ? ORDER BY value",
            (row['classifier_num'],)
        ).fetchall()
        return jsonify([v['value'] for v in values])
    finally:
        if db is not None:
            try:
                db.close()
            except Exception:
                err_logger.exception('investmap_v2_rules_values close error')


def _can_view_investmap_updates() -> bool:
    """Проверяет доступ к просмотру актуализации Инвесткарты."""
    return (
        session.get("role") == "admin"
        or get_user_perm("can_view_investmap_updates")
        or get_user_perm("can_manage_investmap_updates")
    )


def _can_manage_investmap_updates() -> bool:
    """Проверяет доступ к управлению актуализацией Инвесткарты."""
    return (
        session.get("role") == "admin"
        or get_user_perm("can_manage_investmap_updates")
    )


@investmap_bp.route("/investmap/updates")
@login_required
def investmap_updates():
    """Список квартальных планов актуализации Инвесткарты."""
    if not _can_view_investmap_updates():
        abort(403)

    db = get_db()
    return render_template(
        "investmap_data_updates.html",
        plans=list_update_plans(db),
        can_manage_updates=_can_manage_investmap_updates(),
        is_admin=session.get("role") == "admin",
    )

@investmap_bp.route("/investmap/updates/<int:plan_id>")
@login_required
def investmap_updates_plan(plan_id: int):
    """Детали квартального плана актуализации."""
    if not _can_view_investmap_updates():
        abort(403)

    db = get_db()
    plan = get_update_plan_by_id(db, plan_id)
    if plan is None:
        abort(404)

    records = list_update_records(db, plan_id)
    documents_by_record = {
        record["id"]: list_record_documents(db, record["id"])
        for record in records
    }

    return render_template(
        "investmap_data_update_plan.html",
        plan=plan,
        records=records,
        documents_by_record=documents_by_record,
        can_manage_updates=_can_manage_investmap_updates(),
        is_admin=session.get("role") == "admin",
    )

@investmap_bp.route(
    "/investmap/updates/plans/<int:plan_id>/export"
)
@login_required
def investmap_updates_export_plan(plan_id: int):
    """Выгружает итоговый XLSX-файл квартального плана актуализации."""
    if not _can_view_investmap_updates():
        abort(403)

    db = get_db()
    plan = get_update_plan_by_id(db, plan_id)
    if plan is None:
        abort(404)

    records = list_update_records(db, plan_id)
    output = build_update_plan_export_xlsx(plan, records)

    period_start = str(plan["period_start"]).replace("-", ".")
    period_end = str(plan["period_end"]).replace("-", ".")
    filename = (
        f"Итоги_актуализации_Инвесткарты_"
        f"{period_start}-{period_end}.xlsx"
    )

    return send_file(
        output,
        as_attachment=True,
        download_name=filename,
        mimetype=(
            "application/vnd.openxmlformats-officedocument."
            "spreadsheetml.sheet"
        ),
    )

@investmap_bp.route(
    "/investmap/updates/records/<int:record_id>",
    methods=["POST"],
)
@login_required
def investmap_updates_update_record(record_id: int):
    """Сохраняет статус и рабочие данные строки актуализации."""
    if not _can_manage_investmap_updates():
        abort(403)

    plan_id_raw = (request.form.get("plan_id") or "").strip()
    try:
        plan_id = int(plan_id_raw)
    except ValueError:
        abort(400)

    status = (request.form.get("status") or "").strip()
    request_letter_number = request.form.get("request_letter_number")
    response_letter_number = request.form.get("response_letter_number")
    note = request.form.get("note")
    changes_count_raw = (request.form.get("changes_count") or "").strip()
    user_id = session.get("user_id")
    db = get_db()

    try:
        changes_count = int(changes_count_raw or "0")
        if changes_count < 0:
            raise ValueError

        update_record_details(
            db,
            record_id=record_id,
            updated_by_user_id=user_id,
            request_letter_number=request_letter_number,
            response_letter_number=response_letter_number,
            changes_count=changes_count,
            note=note,
        )
        update_record_status(
            db,
            record_id=record_id,
            status=status,
            updated_by_user_id=user_id,
        )
        db.commit()
    except ValueError as error:
        db.rollback()
        flash(str(error) or "Проверьте данные строки.", "danger")
    else:
        flash("Строка актуализации сохранена.", "success")
    finally:
        db.close()

    return redirect(
        url_for("investmap.investmap_updates_plan", plan_id=plan_id)
    )

@investmap_bp.route(
    "/investmap/updates/records/<int:record_id>/documents",
    methods=["POST"],
)
@login_required
def investmap_updates_upload_document(record_id: int):
    """Загружает документ для строки актуализации."""
    if not _can_manage_investmap_updates():
        abort(403)

    plan_id_raw = (request.form.get("plan_id") or "").strip()
    document_type = (request.form.get("document_type") or "").strip()
    uploaded_file = request.files.get("document")
    user_id = session.get("user_id")

    try:
        plan_id = int(plan_id_raw)
    except ValueError:
        abort(400)

    if uploaded_file is None or not uploaded_file.filename:
        flash("Выберите файл для загрузки.", "danger")
        return redirect(
            url_for("investmap.investmap_updates_plan", plan_id=plan_id)
        )

    original_name = uploaded_file.filename
    safe_name = secure_filename(original_name)
    if not safe_name:
        flash("Недопустимое имя файла.", "danger")
        return redirect(
            url_for("investmap.investmap_updates_plan", plan_id=plan_id)
        )

    stored_name = f"{uuid.uuid4().hex}_{safe_name}"
    file_path = os.path.join(INVESTMAP_UPDATES_UPLOAD_DIR, stored_name)

    db = get_db()

    try:
        uploaded_file.save(file_path)
        add_record_document(
            db,
            record_id=record_id,
            document_type=document_type,
            original_name=original_name,
            stored_name=stored_name,
            uploaded_by_user_id=user_id,
        )
        db.commit()
    except (OSError, ValueError, sqlite3.IntegrityError) as error:
        db.rollback()
        if os.path.exists(file_path):
            os.remove(file_path)
        flash(str(error) or "Не удалось загрузить документ.", "danger")
    else:
        flash("Документ загружен.", "success")
    finally:
        db.close()

    return redirect(
        url_for("investmap.investmap_updates_plan", plan_id=plan_id)
    )


@investmap_bp.route(
    "/investmap/updates/documents/<int:document_id>/download"
)
@login_required
def investmap_updates_download_document(document_id: int):
    """Скачивает документ строки актуализации."""
    if not _can_view_investmap_updates():
        abort(403)

    db = get_db()
    document = db.execute(
        """
        SELECT id, stored_name, original_name
        FROM investmap_update_documents
        WHERE id = ?
        """,
        (document_id,),
    ).fetchone()

    if document is None:
        abort(404)

    file_path = os.path.join(
        INVESTMAP_UPDATES_UPLOAD_DIR,
        document["stored_name"],
    )
    if not os.path.isfile(file_path):
        abort(404)

    return send_file(
        file_path,
        as_attachment=True,
        download_name=document["original_name"],
    )

@investmap_bp.route("/investmap/updates/plans", methods=["POST"])
@login_required
def investmap_updates_create_plan():
    """Создаёт или открывает квартальный план актуализации."""
    if not _can_manage_investmap_updates():
        abort(403)

    period_label = (request.form.get("period_label") or "").strip()
    note = (request.form.get("note") or "").strip()
    user_id = session.get("user_id")
    db = get_db()

    try:
        plan, created = create_or_get_update_plan(
            db,
            period_label=period_label,
            created_by_user_id=user_id,
            note=note,
        )
        db.commit()
    except (ValueError, sqlite3.Error) as error:
        db.rollback()
        flash(str(error) or "Не удалось создать план актуализации.", "danger")
        return redirect(url_for("investmap.investmap_updates"))

    if created:
        flash("План актуализации создан.", "success")
    else:
        flash("План за этот период уже существует.", "info")

    return redirect(
        url_for(
            "investmap.investmap_updates_plan",
            plan_id=plan["id"],
        )
    )
