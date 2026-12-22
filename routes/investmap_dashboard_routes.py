# -*- coding: utf-8 -*-
# routes/investmap_dashboard_routes.py — главная раздела «Инвестплощадки»
# и read-only дашборд Инвесткарты.
# Перенесено из routes/investmap_routes.py без изменения логики (этап A6).

from flask import (
    g,
    jsonify,
    render_template,
    request,
    session,
)

from core.auth_utils import (
    admin_required,
    login_required,
    permission_required,
)
from core.kitezh_logger import err_logger
from db import get_db
from routes.investmap_bp import investmap_bp
from services.investmap_rf_api_status import (
    STALE_DAYS,
    get_api_status_overview,
)
from services.investmap_rf_card_removal import remove_card_not_found_in_api
from services.investmap_rf_monitor_queries import (
    get_investmap_dashboard_details,
    get_investmap_dashboard_summary,
    get_investmap_fill_history,
)
from services.investmap_rf_new_platforms import (
    add_new_platform_to_registry,
    get_new_platforms,
    start_background_refresh_all,
)
from services.investmap_rf_region_scan import (
    get_external_objects,
    is_refresh_running,
)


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
    return render_template(
        "investmap_dashboard_external.html",
        api_status_stale_days=STALE_DAYS,
        can_remove_cards=session.get("role") == "admin",
    )


@investmap_bp.route("/investmap/dashboard/api-status")
@login_required
@permission_required("can_view_investmap_dashboard")
def investmap_dashboard_api_status():
    """Возвращает площадки, которые не обновились по результату API-проверки."""
    user = getattr(g, "user", {}).get("login", "unknown")
    db = None

    try:
        db = get_db()
        return jsonify(
            get_api_status_overview(
                db,
                manager_name=request.args.get("manager_name"),
            )
        )

    except ValueError as exc:
        return jsonify({
            "error": str(exc),
        }), 400

    except Exception as exc:
        err_logger.exception(
            "investmap_dashboard_api_status error | user=%s | %s",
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
                    "investmap_dashboard_api_status close error | user=%s",
                    user,
                )


@investmap_bp.route(
    "/investmap/dashboard/api-status/<int:global_id>/remove",
    methods=["POST"],
)
@login_required
@admin_required
def investmap_dashboard_api_status_remove(global_id):
    """Снимает площадку с мониторинга по подтверждённому HTTP 404."""
    user = getattr(g, "user", {}).get("login", "unknown")
    payload = request.get_json(silent=True) or {}
    conn = get_db()

    try:
        result = remove_card_not_found_in_api(
            conn,
            global_id,
            session.get("user_id"),
            payload.get("reason_code"),
            payload.get("reason_text"),
        )
        conn.commit()
        return jsonify({"ok": True, **result})

    except ValueError as exc:
        conn.rollback()
        return jsonify({"ok": False, "error": str(exc)}), 400

    except RuntimeError as exc:
        conn.rollback()
        return jsonify({"ok": False, "error": str(exc)}), 502

    except Exception as exc:
        conn.rollback()
        err_logger.exception(
            "investmap_dashboard_api_status_remove error | user=%s | "
            "global_id=%s | %s",
            user,
            global_id,
            exc,
        )
        return jsonify({
            "ok": False,
            "error": "Не удалось снять площадку с мониторинга.",
        }), 500

    finally:
        conn.close()


@investmap_bp.route("/investmap/dashboard/external")
@login_required
@permission_required("can_view_investmap_dashboard")
def investmap_dashboard_external():
    """Возвращает лоты ДОМ.РФ, частные и новые площадки региона."""
    user = getattr(g, "user", {}).get("login", "unknown")
    db = None

    try:
        db = get_db()
        data = get_external_objects(db)
        data["regular"] = get_new_platforms(db)
        db.commit()
        data["is_running"] = is_refresh_running()
        return jsonify(data)

    except Exception as exc:
        err_logger.exception(
            "investmap_dashboard_external error | user=%s | %s",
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
                    "investmap_dashboard_external close error | user=%s",
                    user,
                )


@investmap_bp.route("/investmap/dashboard/external/refresh", methods=["POST"])
@login_required
@permission_required("can_refresh_investmap_rf_cards")
def investmap_dashboard_external_refresh():
    """Запускает фоновое сканирование региона (ДОМ.РФ, частные, новые)."""
    user = getattr(g, "user", {}).get("login", "unknown")

    try:
        started = start_background_refresh_all(get_db)
        return jsonify({
            "started": started,
            "is_running": True,
        })

    except Exception as exc:
        err_logger.exception(
            "investmap_dashboard_external_refresh error | user=%s | %s",
            user,
            exc,
        )
        return jsonify({
            "error": "Не удалось запустить сканирование.",
        }), 500


@investmap_bp.route(
    "/investmap/dashboard/external/new-platforms/<int:global_id>/add",
    methods=["POST"],
)
@login_required
@permission_required("can_refresh_investmap_rf_cards")
def investmap_dashboard_new_platform_add(global_id):
    """Добавляет площадку из списка новых в отслеживаемые."""
    user = getattr(g, "user", {}).get("login", "unknown")
    conn = get_db()

    try:
        result = add_new_platform_to_registry(
            conn,
            global_id,
            session.get("user_id"),
        )
        conn.commit()
        return jsonify({"ok": True, **result})

    except ValueError as exc:
        conn.rollback()
        return jsonify({"ok": False, "error": str(exc)}), 400

    except RuntimeError as exc:
        conn.rollback()
        return jsonify({"ok": False, "error": str(exc)}), 502

    except Exception as exc:
        conn.rollback()
        err_logger.exception(
            "investmap_dashboard_new_platform_add error | user=%s | "
            "global_id=%s | %s",
            user,
            global_id,
            exc,
        )
        return jsonify({
            "ok": False,
            "error": "Не удалось добавить площадку в отслеживаемые.",
        }), 500

    finally:
        conn.close()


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
