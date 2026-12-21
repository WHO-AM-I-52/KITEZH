# -*- coding: utf-8 -*-
# routes/investmap_monitor_routes.py — read-only мониторинг API-снимков
# Инвесткарты РФ: список, XLSX-выгрузка, карточка и общие хелперы.
# Перенесено из routes/investmap_routes.py без изменения логики (этап A3).

from flask import (
    flash,
    g,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)

from core.auth_utils import (
    get_user_perm,
    login_required,
    permission_required,
)
from core.kitezh_logger import err_logger
from db import get_db
from routes.investmap_bp import investmap_bp
from services.investmap_rf_monitor_export import (
    build_monitor_export_xlsx,
)
from services.investmap_rf_monitor_queries import (
    get_monitor_card_detail,
    get_monitor_cards,
    get_monitor_registry_cards,
    get_monitor_registry_events,
    get_monitor_summary,
)
from services.investmap_rf_removal_reasons import get_removal_reason_stats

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
            'investmap_rf_monitor_reasons.html',
            summary=get_monitor_summary(db),
            cards_page=cards_page,
            registry_cards=get_monitor_registry_cards(
                db,
                global_id=registry_search_global_id,
            ),
            registry_search_global_id=registry_search_global_id,
            registry_events=get_monitor_registry_events(db),
            removal_reason_stats=get_removal_reason_stats(db),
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
            'investmap_rf_monitor_reasons.html',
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
            removal_reason_stats=None,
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
