# -*- coding: utf-8 -*-
# routes/investmap_dashboard_routes.py — главная раздела «Инвестплощадки»
# и read-only дашборд Инвесткарты.
# Перенесено из routes/investmap_routes.py без изменения логики (этап A6).

from flask import (
    g,
    jsonify,
    render_template,
    request,
)

from core.auth_utils import (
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
from services.investmap_rf_monitor_queries import (
    get_investmap_dashboard_details,
    get_investmap_dashboard_summary,
    get_investmap_fill_history,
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
        "investmap_dashboard_status.html",
        api_status_stale_days=STALE_DAYS,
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
